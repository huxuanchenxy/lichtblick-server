import json
import logging
import time
import threading
import hashlib
 
from flask import request
from flask import Blueprint


from app.models import Options
from app.repos import OtherRepo

from app.utils.utils import parse_params, models_to_json, parse_minio_url
from datetime import datetime, timedelta
from app.extensions import minio_client
from app.utils.minio_upload import (
    presign_url, proxy_presigned, list_incomplete, abort_uploads,
)
bp = Blueprint('other', __name__, url_prefix='/other')

repo = OtherRepo()

@bp.route('/getlog', methods=['GET'])
def getLog():
    data = None
    code = 1
    message = ""
    try:
        shujuid = request.args.get('shujuid')
        print("shujuid:::",shujuid);
        row = repo.get_LogById(shujuid)
        data, = row
        # print("data:::",data);        
        code = 0
    except Exception as e:
        message = str(e)    
    return {
        "code": code,
        "data":  data,
        "message": message
    }

@bp.route('/assigntask', methods=['POST'])
def assignTask():
    data = None
    code = 1
    message = ""
    try:
        data_list = request.get_json()
        # print(data_list);
        repo.insert_task(data_list) 
        code = 0                
    except Exception as e:
        message = str(e)
    
    return {
        "code": code,
        "data": data,
        "message": message
    }

@bp.route('/getmd5', methods=['POST'])
@parse_params
def getMd5():
    data = None
    code = 1
    message = ""
    try:
        infos = request.params.get('infos', '')         
        md5_hash = hashlib.md5(infos.encode()).hexdigest()
        data = md5_hash
        code = 0
    except Exception as e:
        message = str(e)
    
    return {
        "code": code,
        "data": data,
        "message": message
    }

@bp.route('/getdatalist', methods=['GET'])
def getDataList():    
    data = None
    datalistId = request.args.get('datalistId')
    # print("datalistId:::",datalistId);
    code = 1
    message = "" 
    try:         
        row = repo.get_DataListfById(datalistId)       
        c_fileLocationMinio,  c_suoshurenwu, c_dangqianzhuangtai = row;
        url = json.loads(c_fileLocationMinio)[0]['url']
        bucket_name , object_name = parse_minio_url(url)
        # print("bucket_name:::",bucket_name);
        # print("object_name:::",object_name);
        
        expiry = timedelta(days=7)
        url2= minio_client.presigned_get_object(
        bucket_name, 
        object_name, 
        expires=expiry
       )
        # print("url:::",url);
        data = {
            "c_fileLocationMinio": url2,
            "c_suoshurenwu": c_suoshurenwu,
            "c_dangqianzhuangtai": c_dangqianzhuangtai,
        }
        code = 0
    except Exception as e:
        message = str(e)
    return {
        "code": code,
        "data":  data,
        "message": message
    }

@bp.route('/get_objects', methods=['GET'])
def getObjects():
    data = None
    code = 1
    message = ""
    try:
        data = repo.get_Objects()
        code = 0
    except Exception as e:
        message = str(e)
    
    return {
        "code": code,
        "data": models_to_json(data),
        "message": message
    }

@bp.route('/get_targets', methods=['GET'])
def getTargets():
    data = None
    code = 1
    message = ""
    try:
        data = repo.get_Targets()
        code = 0
    except Exception as e:
        message = str(e)
    
    return {
        "code": code,
        "data": models_to_json(data),
        "message": message
    }

@bp.route('/get_skills', methods=['GET'])
def getSkills():
    data = None
    code = 1
    message = ""
    try:
        data = repo.get_Skills()
        code = 0
    except Exception as e:
        message = str(e)
    
    return {
        "code": code,
        "data": models_to_json(data),
        "message": message
    }

@bp.route('/get_steps', methods=['GET'])
def getSteps():
    data = None
    code = 1
    message = ""
    try:
        taskId = request.args.get('taskId')
        taskAction = request.args.get('taskAction')
        data = []
        if taskId != "":
            data = repo.get_Steps_by_taskId(taskId)
        else:
            data = repo.get_Steps_by_taskAction(taskAction)
        
        v_data = []
        for item in data:
            c_caijidongzuo, caijibuzhouId, c_buzhoumiaoshu = item
            v_data.append({
                "c_caijidongzuo": c_caijidongzuo,
                "caijibuzhouId": caijibuzhouId,
                "c_buzhoumiaoshu": c_buzhoumiaoshu,
            })
        code = 0
    except Exception as e:
        message = str(e)
    
    return {
        "code": code,
        "data": v_data,
        "message": message
    }


# ---------------- 大文件上传：路径 A（拿签名）+ 路径 B（数据透传） ----------------
@bp.route('/presign', methods=['POST'])
def presign():
    """
    生成 MinIO SigV4 预签名 URL，供前端 Uppy 的 signRequest 使用。
    请求体：{"method": "PUT|POST|GET|DELETE", "key": "uploads/xxx", "uploadId": "...", "partNumber": 1}

    返回同时兼容两种读取方式：
      - Uppy 侧读顶层 url（与 biaozhu 的 server.mjs 一致）
      - 项目惯例读 {"code":0,"data":{"url":...}}
    """
    data = None
    code = 1
    message = ""
    try:
        payload = request.get_json(silent=True) or {}
        method = str(payload.get('method', 'PUT')).upper()
        key = payload.get('key', '')
        upload_id = payload.get('uploadId') or None
        part_number = payload.get('partNumber')
        url = presign_url(method, key, upload_id, part_number)
        data = {"url": url}
        code = 0
    except Exception as e:
        message = str(e)

    result = {"code": code, "data": data, "message": message}
    if data and 'url' in data:
        result['url'] = data['url']  # 兼容 Uppy：data.url
    return result


@bp.route('/s3/<path:s3_path>', methods=['GET', 'PUT', 'POST', 'DELETE', 'HEAD', 'OPTIONS'])
def s3_proxy(s3_path):
    """
    MinIO 透传代理：浏览器把分片 PUT 到本接口（URL 已带签名），
    服务端不改签名、只把 host 头换回 MinIO 并流式转发 body，响应原样回传。
    s3_path 形如 drivdernet_abc/uploads/xxx（含桶名）。

    跨域预检（OPTIONS）必须在此短路返回 200：若透传给 MinIO，MinIO 不认
    OPTIONS 会返回非 2xx，导致浏览器 CORS 预检失败。CORS 响应头由全局
    flask-cors 的 after_request 自动补齐。
    """
    if request.method == 'OPTIONS':
        return '', 200
    return proxy_presigned(request)


@bp.route('/incomplete', methods=['GET'])
def incomplete():
    """
    列出未完成的上传（对象浏览器看不到，必须走 ListMultipartUploads）。
    对应 server.mjs GET /upload-api/incomplete。
    query: ?prefix=uploads/（可选，桶内前缀）
    返回 { bucket, count, uploads: [{ key, uploadId, initiated, parts, bytes, mb }] }
    —— 顶层字段，与 biaozhu 前端直接 res.json().uploads 对齐，不加 code 包装。
    """
    from flask import jsonify
    try:
        prefix = request.args.get('prefix', '') or ''
        return jsonify(list_incomplete(prefix))
    except Exception as e:
        return jsonify({'error': str(e)}), 502


@bp.route('/incomplete/abort', methods=['POST'])
def incomplete_abort():
    """
    按 key + uploadId 精确中止分片上传（幂等，重复删返回失败但整体 200）。
    body: { uploads: [{ key, uploadId }] } 或 { key, uploadId }
    返回 { total, succeeded, results } —— 顶层字段，与前端 abortOrphans 对齐。
    """
    from flask import jsonify
    try:
        payload = request.get_json(silent=True) or {}
        uploads = payload.get('uploads')
        if not isinstance(uploads, list):
            if payload.get('key') and payload.get('uploadId'):
                uploads = [{'key': payload['key'], 'uploadId': payload['uploadId']}]
            else:
                uploads = []
        if not uploads:
            return jsonify({'error': '缺少 uploads 数组或 key + uploadId'}), 400
        if len(uploads) > 100:
            return jsonify({'error': '单次最多清理 100 个上传会话'}), 400
        return jsonify(abort_uploads(uploads))
    except Exception as e:
        return jsonify({'error': f'中止上传失败：{e}'}), 500
