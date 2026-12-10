# -*- coding: utf-8 -*-
"""
MinIO 大文件上传的 SigV4 预签名 + 流式透传代理。

从 biaozhu 项目的 server.mjs 移植（路径 A：拿签名；路径 B：数据透传）。
密钥只留在服务端 Flask app.config，不进入前端包；浏览器请求同源代理，MinIO 侧无需配 CORS。

对外两个函数（供 app/views/other_view.py 的路由入口调用）：
    presign_url(method, key, upload_id=None, part_number=None, now=None) -> str
    proxy_presigned(request) -> flask.Response

配置来源（current_app.config，来自 config.ini 的 [UPLOAD_MINIO]，与原有 [MINIO] 隔离）：
    UPLOAD_MINIO_ENDPOINT   端点，如 http://10.89.14.234:12001（或 host:port）
    UPLOAD_MINIO_ACCESS_KEY Access Key
    UPLOAD_MINIO_SECRET_KEY Secret Key
    UPLOAD_MINIO_SECURE     是否 https（默认 False）
    UPLOAD_MINIO_BUCKET     桶名（默认 drivdernet_abc）
    UPLOAD_PRESIGN_EXPIRES  预签名 URL 有效期秒（默认 3600）
    UPLOAD_PROXY_PREFIX     预签名 URL 里的 API 前缀（默认 /other，函数内部会拼 /s3，须与路由一致）
以上缺任一键时回退到旧键（MINIO_URL/MINIO_ACCESS_KEY/...），保证老环境仍可启动。
"""

import hashlib
import hmac
import http.client
import re
from datetime import datetime, timezone
from urllib.parse import quote, unquote, urlsplit

from flask import Response, current_app, has_app_context, request

REGION = 'us-east-1'
SERVICE = 's3'
ALGORITHM = 'AWS4-HMAC-SHA256'
UNSIGNED_PAYLOAD = 'UNSIGNED-PAYLOAD'
CHUNK = 1024 * 1024  # 透传读块大小 1 MiB，2G 文件不整体进内存

# 逐跳响应头不能透传给浏览器
HOP_BY_HOP = {
    'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization',
    'te', 'trailer', 'trailers', 'transfer-encoding', 'upgrade', 'content-encoding',
}


# ---------------------------------------------------------------- 配置
def _config(overrides=None):
    """从 Flask app.config 汇总配置；overrides 仅用于独立测试。"""
    # 大文件上传专用配置来自 [UPLOAD_MINIO]（app.config 的 UPLOAD_MINIO_*），
    # 与原有业务的 [MINIO] 完全隔离；缺失时回退旧键，保证老环境仍能启动。
    # 脱离 Flask 应用上下文（如单元测试）时用空配置，完整 overrides 仍可用。
    if has_app_context():
        source = current_app.config
        cfg = {
            'minio_url': source.get('UPLOAD_MINIO_ENDPOINT')
                         or source.get('MINIO_URL', '127.0.0.1:9000'),
            'access_key': source.get('UPLOAD_MINIO_ACCESS_KEY')
                          or source.get('MINIO_ACCESS_KEY', ''),
            'secret_key': source.get('UPLOAD_MINIO_SECRET_KEY')
                          or source.get('MINIO_SECRET_KEY', ''),
            'secure': bool(source.get('UPLOAD_MINIO_SECURE',
                                      source.get('MINIO_SECURE_CONNECTION', False))),
            'bucket': source.get('UPLOAD_MINIO_BUCKET')
                      or source.get('MINIO_BUCKET', 'drivdernet_abc'),
            'expires': int(source.get('UPLOAD_PRESIGN_EXPIRES', 3600)),
            'proxy_prefix': source.get('UPLOAD_PROXY_PREFIX', '/other'),
        }
    else:
        cfg = {
            'minio_url': '127.0.0.1:9000', 'access_key': '', 'secret_key': '',
            'secure': False, 'bucket': 'drivdernet_abc', 'expires': 3600,
            'proxy_prefix': '/other',
        }
    if overrides:
        cfg.update(overrides)
    return cfg


def _split_endpoint(url):
    """把 'host:port' 或 'http(s)://host:port' 拆成 (host头, hostname, port)。"""
    if '://' in url:
        parsed = urlsplit(url)
        host = parsed.netloc
        hostname = parsed.hostname
        port = parsed.port or (443 if parsed.scheme == 'https' else 80)
        return host, hostname, port
    host = url
    hostname, _, port = url.partition(':')
    return host, hostname, int(port or 80)


# ---------------------------------------------------------------- SigV4 基础
def strict_encode_component(value):
    """
    等价于 server.mjs 的 strictEncodeComponent：
    JS encodeURIComponent 后再把 ! ' ( ) * 也编码掉，最终只保留 A-Za-z0-9-_.~。
    Python quote(safe='') 的保留集正好是 RFC3986 unreserved（A-Za-z0-9_.-~），与此一致。
    """
    return quote(str(value), safe='')


def strict_encode_path(path):
    """按段规范化路径：先 decode 再严格 encode，保证 线上路径 == 签名 canonical == MinIO canonical。"""
    return '/'.join(
        strict_encode_component(unquote(seg)) for seg in path.split('/')
    )


def canonical_query_of(params):
    """把 [(k, v), ...] 编成 SigV4 canonical query string：按 key 字典序、RFC3986 严格编码。"""
    encoded = [(strict_encode_component(k), strict_encode_component(v)) for k, v in params]
    encoded.sort(key=lambda kv: kv[0])
    return '&'.join(f'{k}={v}' for k, v in encoded)


def sha256_hex(text):
    return hashlib.sha256(text.encode('utf-8') if isinstance(text, str) else text).hexdigest()


def hmac_sha256(key, msg):
    key_b = key.encode('utf-8') if isinstance(key, str) else key
    msg_b = msg.encode('utf-8') if isinstance(msg, str) else msg
    return hmac.new(key_b, msg_b, hashlib.sha256).digest()


def amz_date_of(dt):
    """UTC 时间 -> 20261207T072703Z。"""
    return dt.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')


# ---------------------------------------------------------------- 核心：预签名（纯函数）
def build_presign(*, host, access_key, secret_key, bucket, method, key,
                  upload_id=None, part_number=None, expires=3600,
                  proxy_prefix='/other', now=None):
    """
    生成一条预签名 URL（指向同源代理，而非 MinIO 直连）。
    now 可注入 datetime，便于与 Node 版逐字节比对签名。
    """
    if not access_key or not secret_key:
        raise ValueError('未配置 MinIO 密钥（MINIO_ACCESS_KEY / MINIO_SECRET_KEY）')

    object_key = str(key or '').lstrip('/')
    if not object_key:
        raise ValueError('对象 key 为空')

    pathname = strict_encode_path(f'/{bucket}/{object_key}')
    now = now or datetime.now(timezone.utc)
    amz_date = amz_date_of(now)
    date_stamp = amz_date[:8]
    scope = f'{date_stamp}/{REGION}/{SERVICE}/aws4_request'

    params = [
        ('X-Amz-Algorithm', ALGORITHM),
        ('X-Amz-Credential', f'{access_key}/{scope}'),
        ('X-Amz-Date', amz_date),
        ('X-Amz-Expires', str(expires)),
        ('X-Amz-SignedHeaders', 'host'),
    ]
    # Uppy signRequest 会为 6 种操作调用：
    #   PUT{key}                     -> PutObject
    #   POST{key}（无 uploadId）      -> CreateMultipartUpload，带 uploads 空参数
    #   PUT{key,uploadId,partNumber} -> UploadPart
    #   GET{key,uploadId}            -> ListParts
    #   POST{key,uploadId}           -> CompleteMultipartUpload
    #   DELETE{key,uploadId}         -> AbortMultipartUpload
    if method == 'POST' and not upload_id:
        params.append(('uploads', ''))
    if upload_id:
        params.append(('uploadId', str(upload_id)))
    if part_number is not None:
        params.append(('partNumber', str(part_number)))

    canonical_request = '\n'.join([
        method,
        pathname,
        canonical_query_of(params),
        f'host:{host}\n',
        'host',
        UNSIGNED_PAYLOAD,
    ])
    string_to_sign = '\n'.join([
        ALGORITHM, amz_date, scope, sha256_hex(canonical_request),
    ])
    k_date = hmac_sha256(f'AWS4{secret_key}', date_stamp)
    k_region = hmac_sha256(k_date, REGION)
    k_service = hmac_sha256(k_region, SERVICE)
    k_signing = hmac_sha256(k_service, 'aws4_request')
    signature = hmac.new(k_signing, string_to_sign.encode('utf-8'), hashlib.sha256).hexdigest()

    params.append(('X-Amz-Signature', signature))
    query = canonical_query_of(params)
    prefix = proxy_prefix.rstrip('/')
    return f'{prefix}/s3{pathname}?{query}'


def presign_url(method, key, upload_id=None, part_number=None, now=None, overrides=None):
    """从 Flask 配置读取参数并生成预签名 URL（路由入口用这个）。"""
    cfg = _config(overrides)
    host, _, _ = _split_endpoint(cfg['minio_url'])
    return build_presign(
        host=host,
        access_key=cfg['access_key'],
        secret_key=cfg['secret_key'],
        bucket=cfg['bucket'],
        method=method,
        key=key,
        upload_id=upload_id,
        part_number=part_number,
        expires=cfg['expires'],
        proxy_prefix=cfg['proxy_prefix'],
        now=now,
    )


# ---------------------------------------------------------------- 核心：流式透传
def proxy_presigned(req):
    """
    把 /other/s3/<bucket>/<key>?<预签名参数> 流式透传到 MinIO。
    URL 已含 X-Amz-Signature，服务端不重新签名；只把 host 头改回 MinIO host，
    body 用流分块转发（request.stream -> upstream.send），2G 文件不整体进内存。
    """
    cfg = _config()
    host, hostname, port = _split_endpoint(cfg['minio_url'])
    conn_cls = __import__('http.client', fromlist=['HTTPSConnection']).HTTPSConnection \
        if cfg['secure'] else __import__('http.client', fromlist=['HTTPConnection']).HTTPConnection

    # 还原规范化路径：Flask <path:...> 给的是解码后的串，strict_encode_path 会重新规范化；
    # 无论进来的是编码还是解码形式，结果都与签名时的 canonical pathname 一致。
    s3_path = (req.view_args or {}).get('s3_path', '')
    minio_path = strict_encode_path('/' + str(s3_path).lstrip('/'))
    raw_query = req.query_string.decode('latin-1')  # 原始 query，签名基于它，不能解码
    target = minio_path + (('?' + raw_query) if raw_query else '')

    conn = conn_cls(hostname, port, timeout=300)
    try:
        conn.putrequest(req.method, target, skip_host=True, skip_accept_encoding=True)
        conn.putheader('Host', host)
        for name in ('Content-Type', 'Content-Length'):
            if name in req.headers:
                conn.putheader(name, req.headers[name])
        conn.endheaders()

        # PUT/POST 可能带 body（分片数据 / CompleteMultipartUpload 的 XML），逐块转发
        if req.method in ('PUT', 'POST'):
            while True:
                chunk = req.stream.read(CHUNK)
                if not chunk:
                    break
                conn.send(chunk)

        upstream = conn.getresponse()
        payload = upstream.read()
        status = upstream.status

        # 先取出需要的头，再关闭连接（关闭后 headers 不可再读）。
        # 排除 access-control-*：CORS 头统一交给 flask-cors 的 after_request 补充。
        # 关键：绝不能在这里手动设 Access-Control-Allow-Origin——flask-cors 见到响应
        # 已有该头就跳过，导致 Access-Control-Expose-Headers 缺失，Uppy 读不到 ETag。
        headers = [
            (name, value) for name, value in upstream.getheaders()
            if name.lower() not in HOP_BY_HOP
            and not name.lower().startswith('access-control-')
        ]
    except Exception as exc:
        return Response(
            f'{{"error": "MinIO 上传代理失败：{exc}"}}',
            status=502,
            content_type='application/json; charset=utf-8',
        )
    finally:
        conn.close()

    resp = Response(payload, status=status)
    for name, value in headers:
        resp.headers[name] = value
    # 不手动设 Access-Control-Allow-Origin/Expose-Headers，由 flask-cors 统一补齐（含 ETag）。
    return resp


# ================================================================
# 服务端直连签名（列未完成上传 / 统计分片 / 中止），对应 server.mjs 的
# buildAuth + signedRequest。与预签名不同：这里用 Authorization 头签三个头。
# ================================================================
EMPTY_SHA256 = sha256_hex(b'')
SIGNED_HEADERS = 'host;x-amz-content-sha256;x-amz-date'


def build_authorization(*, method, pathname, canonical_query, host,
                        access_key, secret_key, now=None):
    """复刻 server.mjs buildAuth：返回 (authorization 头, amz_date)。"""
    now = now or datetime.now(timezone.utc)
    amz_date = amz_date_of(now)
    date_stamp = amz_date[:8]
    scope = f'{date_stamp}/{REGION}/{SERVICE}/aws4_request'
    canonical_headers = (
        f'host:{host}\n'
        f'x-amz-content-sha256:{EMPTY_SHA256}\n'
        f'x-amz-date:{amz_date}\n'
    )
    canonical_request = '\n'.join([
        method, pathname, canonical_query,
        canonical_headers, SIGNED_HEADERS, EMPTY_SHA256,
    ])
    string_to_sign = '\n'.join([
        ALGORITHM, amz_date, scope, sha256_hex(canonical_request),
    ])
    k_date = hmac_sha256(f'AWS4{secret_key}', date_stamp)
    k_region = hmac_sha256(k_date, REGION)
    k_service = hmac_sha256(k_region, SERVICE)
    k_signing = hmac_sha256(k_service, 'aws4_request')
    signature = hmac.new(
        k_signing, string_to_sign.encode('utf-8'), hashlib.sha256
    ).hexdigest()
    authorization = (
        f'{ALGORITHM} Credential={access_key}/{scope}, '
        f'SignedHeaders={SIGNED_HEADERS}, Signature={signature}'
    )
    return authorization, amz_date


def signed_request(method, pathname, query='', now=None, overrides=None):
    """
    服务端签名直连 MinIO（不经浏览器、不经代理），返回 (status_code, body_bytes)。
    query 可带或不带前导 '?'。
    """
    cfg = _config(overrides)
    if not cfg['access_key'] or not cfg['secret_key']:
        raise ValueError('未配置 MinIO 密钥（MINIO_ACCESS_KEY / MINIO_SECRET_KEY）')
    host, hostname, port = _split_endpoint(cfg['minio_url'])
    canonical_query = query[1:] if query.startswith('?') else query
    authorization, amz_date = build_authorization(
        method=method, pathname=pathname, canonical_query=canonical_query,
        host=host, access_key=cfg['access_key'], secret_key=cfg['secret_key'],
        now=now,
    )
    conn_cls = http.client.HTTPSConnection if cfg['secure'] else http.client.HTTPConnection
    target = pathname + (('?' + canonical_query) if canonical_query else '')
    conn = conn_cls(hostname, port, timeout=30)
    try:
        conn.putrequest(method, target, skip_host=True, skip_accept_encoding=True)
        conn.putheader('Host', host)
        conn.putheader('X-Amz-Date', amz_date)
        conn.putheader('X-Amz-Content-Sha256', EMPTY_SHA256)
        conn.putheader('Authorization', authorization)
        conn.endheaders()
        upstream = conn.getresponse()
        payload = upstream.read()
        return upstream.status, payload
    finally:
        conn.close()


def _parse_incomplete_xml(xml):
    """解析 ListMultipartUploads 的 XML（正则，对齐 server.mjs parseIncompleteXml）。"""
    uploads = []
    for block in re.findall(r'<Upload>([\s\S]*?)</Upload>', xml):
        def pick(tag):
            m = re.search(rf'<{tag}>([^<]*)</{tag}>', block)
            return m.group(1) if m else ''
        key = pick('Key')
        try:
            key = unquote(key)
        except Exception:
            pass
        uploads.append({
            'key': key,
            'uploadId': pick('UploadId'),
            'initiated': pick('Initiated'),
        })
    truncated = bool(re.search(r'<IsTruncated>\s*true\s*</IsTruncated>', xml, re.I))
    m = re.search(r'<NextKeyMarker>([^<]*)</NextKeyMarker>', xml)
    next_key = m.group(1) if m else ''
    m = re.search(r'<NextUploadIdMarker>([^<]*)</NextUploadIdMarker>', xml)
    next_id = m.group(1) if m else ''
    return {'uploads': uploads, 'truncated': truncated,
            'nextKey': next_key, 'nextId': next_id}


def _parts_summary(object_key, upload_id, overrides=None):
    """ListParts 统计某会话已传的分片数与字节数。"""
    cfg = _config(overrides)
    pathname = strict_encode_path(f"/{cfg['bucket']}/{object_key}")
    params = [('uploadId', upload_id), ('encoding-type', 'url')]
    query = '?' + canonical_query_of(params)
    status, payload = signed_request('GET', pathname, query, overrides=overrides)
    xml = payload.decode('utf-8', 'replace')
    if status != 200:
        return {'parts': None, 'bytes': None, 'error': f'HTTP {status}'}
    sizes = [int(n) for n in re.findall(r'<Size>(\d+)</Size>', xml)]
    return {'parts': len(sizes), 'bytes': sum(sizes)}


def list_incomplete(prefix='', overrides=None):
    """
    列出未完成的上传及每个会话已传大小。
    对应 server.mjs handleIncomplete，返回 {bucket, count, uploads:[...]}。
    """
    cfg = _config(overrides)
    bucket = cfg['bucket']
    # 前端传进来的 prefix 可能带桶名，去掉
    if prefix == bucket:
        prefix = ''
    elif prefix.startswith(bucket + '/'):
        prefix = prefix[len(bucket) + 1:]

    pathname = strict_encode_path(f'/{bucket}')
    uploads = []
    key_marker = ''
    upload_id_marker = ''
    for _ in range(20):  # 最多 20 页，防死循环
        params = [('encoding-type', 'url'), ('max-uploads', '1000'), ('prefix', prefix), ('uploads', '')]
        if key_marker:
            params.append(('key-marker', key_marker))
        if upload_id_marker:
            params.append(('upload-id-marker', upload_id_marker))
        query = '?' + canonical_query_of(params)
        status, payload = signed_request('GET', pathname, query, overrides=overrides)
        xml = payload.decode('utf-8', 'replace')
        if status != 200:
            raise RuntimeError(
                f'列未完成上传失败 HTTP {status}: {xml[:800]}'
            )
        parsed = _parse_incomplete_xml(xml)
        for u in parsed['uploads']:
            summary = {'parts': None, 'bytes': None}
            try:
                summary = _parts_summary(u['key'], u['uploadId'], overrides)
            except Exception as exc:
                summary['error'] = str(exc)
            mb = (round(summary['bytes'] / 1048576 * 100) / 100
                  if summary.get('bytes') is not None else None)
            uploads.append({**u, **summary, 'mb': mb})
        if not parsed['truncated'] or (not parsed['nextKey'] and not parsed['nextId']):
            break
        key_marker = parsed['nextKey']
        upload_id_marker = parsed['nextId']
    return {'bucket': bucket, 'count': len(uploads), 'uploads': uploads}


def abort_uploads(items, overrides=None):
    """
    按 key + uploadId 精确中止分片上传（不做前缀/模糊匹配）。
    对应 server.mjs handleAbortIncomplete，返回 {total, succeeded, results}。
    """
    cfg = _config(overrides)
    bucket = cfg['bucket']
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
            pathname = strict_encode_path(f'/{bucket}/{key}')
            query = '?' + canonical_query_of([('uploadId', upload_id)])
            status, payload = signed_request(
                'DELETE', pathname, query, overrides=overrides
            )
            entry['status'] = status
            entry['ok'] = (status == 204)
            if not entry['ok']:
                entry['error'] = payload.decode('utf-8', 'replace')[:300]
        except Exception as exc:
            entry['error'] = str(exc)
        results.append(entry)
    return {
        'total': len(results),
        'succeeded': sum(1 for r in results if r['ok']),
        'results': results,
    }
