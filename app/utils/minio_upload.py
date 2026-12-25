# -*- coding: utf-8 -*-
"""
MinIO 大文件上传：预签名直连 + 未完成上传管理。

方案 A：浏览器拿预签名 URL 后直连 MinIO，Flask 只负责签名和管理会话，
不做字节流透传。底层 MinIO 操作全部走 minio SDK 的 Minio 客户端方法，
本模块不自己发任何 HTTP 请求（与 download_minio.py 的用法一致）。

配置来源：config.ini 的 [UPLOAD_MINIO]，由 create_app 读入 app.config：
    UPLOAD_MINIO_ENDPOINT / UPLOAD_MINIO_ACCESS_KEY / UPLOAD_MINIO_SECRET_KEY /
    UPLOAD_MINIO_SECURE / UPLOAD_MINIO_BUCKET / UPLOAD_PRESIGN_EXPIRES

本模块用这些键构造一个「上传专用」的 Minio SDK 客户端，而不是复用全局
minio_client —— 因为后者由 __init__.py 从 [MINIO] 初始化，与上传用的
[UPLOAD_MINIO] 是两套配置。config.ini 和 app/__init__.py 均保持项目原样，
未作任何改动；本模块是上传改动的唯一落点。

对外三个函数（供 app/views/other_view.py 的路由入口调用），返回结构保持不变：
    presign_url(method, key, upload_id=None, part_number=None, ...) -> str
    list_incomplete(prefix='', ...) -> dict
    abort_uploads(items, ...) -> dict
"""

from datetime import timedelta
from urllib.parse import urlsplit

from flask import current_app, has_app_context
from minio import Minio


# ---------------------------------------------------------------- 配置 / 客户端
def _config(overrides=None):
    """从 app.config 汇总上传专用 MinIO 配置；overrides 仅用于独立测试。"""
    if has_app_context():
        cfg = {
            'endpoint': current_app.config.get('UPLOAD_MINIO_ENDPOINT') or '127.0.0.1:9000',
            'access_key': current_app.config.get('UPLOAD_MINIO_ACCESS_KEY') or 'minioadmin',
            'secret_key': current_app.config.get('UPLOAD_MINIO_SECRET_KEY') or 'minioadmin',
            'secure': bool(current_app.config.get('UPLOAD_MINIO_SECURE', False)),
            'bucket': current_app.config.get('UPLOAD_MINIO_BUCKET') or 'drivdernet_abc',
            'expires': int(current_app.config.get('UPLOAD_PRESIGN_EXPIRES') or 3600),
        }
    else:
        # 脱离 Flask 上下文时的兜底（仅测试/脚本用），真实值仍来自 [UPLOAD_MINIO]
        cfg = {
            'endpoint': '127.0.0.1:9000',
            'access_key': 'minioadmin',
            'secret_key': 'minioadmin',
            'secure': False,
            'bucket': 'drivdernet_abc',
            'expires': 3600,
        }
    if overrides:
        cfg.update(overrides)
    return cfg


def _client(cfg):
    """按 [UPLOAD_MINIO] 配置构造 Minio SDK 客户端；endpoint 需剥掉 http(s)://。"""
    endpoint = str(cfg['endpoint']).strip()
    if '://' in endpoint:
        endpoint = urlsplit(endpoint).netloc
    return Minio(
        endpoint,
        access_key=cfg['access_key'],
        secret_key=cfg['secret_key'],
        secure=cfg['secure'],
    )


# ---------------------------------------------------------------- 预签名（SDK）
def presign_url(method, key, upload_id=None, part_number=None,
                now=None, overrides=None, bucket=None):
    """
    用 minio SDK 客户端的 get_presigned_url 生成一条直连 MinIO 的预签名 URL。

    method/key/uploadId/partNumber 语义由 Uppy AwsS3 的 signRequest 决定：
        PUT  key                           -> PutObject（单文件）
        POST key（无 uploadId）             -> CreateMultipartUpload，带空 uploads 参数
        PUT  key + uploadId + partNumber    -> UploadPart
        GET  key + uploadId                 -> ListParts
        POST key + uploadId                 -> CompleteMultipartUpload
        DELETE key + uploadId               -> AbortMultipartUpload

    注意：Uppy 把本函数返回的 URL 原样交给 XHR，不会自行追加 query，
    所以 uploads / uploadId / partNumber 必须在这里作为 extra_query_params 传入签名。
    now 可注入 datetime（对应 SDK 的 request_date），便于测试。
    """
    cfg = _config(overrides)
    object_key = str(key or '').lstrip('/')
    if not object_key:
        raise ValueError('对象 key 为空')

    method = str(method or 'PUT').upper()
    extra_params = {}
    # CreateMultipartUpload：S3 约定用空值的 uploads 参数标识
    if method == 'POST' and not upload_id:
        extra_params['uploads'] = ''
    if upload_id:
        extra_params['uploadId'] = str(upload_id)
    if part_number is not None:
        extra_params['partNumber'] = str(part_number)

    kwargs = {}
    if now is not None:
        kwargs['request_date'] = now
    client = _client(cfg)
    return client.get_presigned_url(
        method,
        bucket or cfg['bucket'],
        object_key,
        expires=timedelta(seconds=cfg['expires']),
        extra_query_params=extra_params,
        **kwargs,
    )


# ---------------------------------------------------------------- 文件夹打包（SDK）
def pack_folder_to_minio(prefix, zip_key=None, top_name=None, bucket=None, chunk_size=64 * 1024):
    """把 MinIO 目录前缀下的所有对象流式打包成 zip，并回传到同桶指定 key。

    - 用 tempfile.TemporaryFile 落磁盘中转（自动删除），内存占用恒定，可处理 GB 级 LeRobot 数据集；
    - ZIP_STORED 不二次压缩（parquet/mp4/mcap 等本身已压缩），避免 CPU 成为瓶颈；
    - zip 内保留 <top_name>/<相对路径> 完整目录结构（top_name 默认为文件夹名）。

    返回 {'bucket', 'zipKey', 'size', 'files'}。
    """
    import tempfile
    import zipfile

    cfg = _config()
    bucket = bucket or cfg['bucket']
    prefix = str(prefix or '').lstrip('/')
    if not prefix.endswith('/'):
        prefix += '/'
    zip_key = str(zip_key if zip_key is not None else (prefix.rstrip('/') + '.zip')).lstrip('/')
    top_name = top_name or prefix.rstrip('/').rsplit('/', 1)[-1] or 'folder'

    client = _client(cfg)
    objects = list(client.list_objects(bucket, prefix=prefix, recursive=True))
    if not objects:
        raise ValueError(f'目录下没有可打包的对象：{bucket}/{prefix}')

    with tempfile.TemporaryFile() as tmp:
        with zipfile.ZipFile(tmp, 'w', compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
            for obj in objects:
                rel = obj.object_name[len(prefix):].lstrip('/')
                if not rel:
                    continue
                arcname = f"{top_name}/{rel}"
                resp = client.get_object(bucket, obj.object_name)
                try:
                    with zf.open(arcname, 'w', force_zip64=True) as entry:
                        for chunk in resp.stream(chunk_size):
                            entry.write(chunk)
                finally:
                    resp.close()
                    resp.release_conn()
        size = tmp.tell()
        tmp.seek(0)
        client.put_object(
            bucket, zip_key, tmp, length=size,
            content_type='application/zip',
            num_parallel_uploads=1,  # 同一文件句柄只顺序读取，避免并发读串位
        )
    return {'bucket': bucket, 'zipKey': zip_key, 'size': size, 'files': len(objects)}


# ---------------------------------------------------------------- 未完成上传（SDK）
def _parts_summary(client, object_key, upload_id, bucket):
    """ListParts 统计某会话已传的分片数与字节数。"""
    result = client._list_parts(bucket, object_key, upload_id)
    parts = result.parts or []
    return {
        'parts': len(parts),
        'bytes': sum((p.size or 0) for p in parts),
    }


def list_incomplete(prefix='', overrides=None):
    """
    列出未完成的上传及每个会话已传大小（SDK ListMultipartUploads + ListParts）。
    对应前端 GET /other/incomplete，返回 {bucket, count, uploads:[...]} 顶层字段。
    """
    cfg = _config(overrides)
    bucket = cfg['bucket']
    client = _client(cfg)
    # 前端传进来的 prefix 可能带桶名，去掉
    if prefix == bucket:
        prefix = ''
    elif prefix.startswith(bucket + '/'):
        prefix = prefix[len(bucket) + 1:]

    uploads = []
    key_marker = ''
    upload_id_marker = ''
    for _ in range(20):  # 最多 20 页，防死循环
        result = client._list_multipart_uploads(
            bucket,
            prefix=prefix,
            max_uploads=1000,
            key_marker=key_marker or None,
            upload_id_marker=upload_id_marker or None,
        )
        for u in result.uploads:
            summary = {'parts': None, 'bytes': None}
            try:
                summary = _parts_summary(client, u.object_name, u.upload_id, bucket)
            except Exception as exc:
                summary['error'] = str(exc)
            mb = (round(summary['bytes'] / 1048576 * 100) / 100
                  if summary.get('bytes') is not None else None)
            initiated = (u.initiated_time.isoformat()
                         if getattr(u, 'initiated_time', None) else '')
            uploads.append({
                'key': u.object_name,
                'uploadId': u.upload_id,
                'initiated': initiated,
                **summary,
                'mb': mb,
            })
        if not result.is_truncated or (
                not result.next_key_marker and not result.next_upload_id_marker):
            break
        key_marker = result.next_key_marker or ''
        upload_id_marker = result.next_upload_id_marker or ''
    return {'bucket': bucket, 'count': len(uploads), 'uploads': uploads}


def abort_uploads(items, overrides=None):
    """
    按 key + uploadId 精确中止分片上传（SDK AbortMultipartUpload，不做模糊匹配）。
    对应前端 POST /other/incomplete/abort，返回 {total, succeeded, results}。
    """
    cfg = _config(overrides)
    bucket = cfg['bucket']
    client = _client(cfg)
    results = []
    for item in items:
        key = str(item.get('key') or '').lstrip('/')
        upload_id = str(item.get('uploadId') or '')
        entry = {'key': key, 'uploadId': upload_id, 'ok': False}
        if not key or not upload_id:
            entry['error'] = 'key 或 uploadId 为空'
            results.append(entry)
            continue
        try:
            client._abort_multipart_upload(bucket, key, upload_id)
            entry['status'] = 204
            entry['ok'] = True
        except Exception as exc:
            status = getattr(exc, 'code', None)
            entry['status'] = status
            entry['error'] = status or str(exc)
        results.append(entry)
    return {
        'total': len(results),
        'succeeded': sum(1 for r in results if r['ok']),
        'results': results,
    }
