import json
import logging
import time
import threading
import hashlib
 
from flask import request
from flask import Blueprint


from app.models import Options
from app.repos import OtherRepo, DataListRepo, ProjectRepo

from app.utils.utils import parse_params, models_to_json, parse_minio_url
from datetime import datetime, timedelta
from app.extensions import minio_client
from app.utils.minio_upload import (
    presign_url, list_incomplete, abort_uploads,
)
bp = Blueprint('other', __name__, url_prefix='/other')

repo = OtherRepo()
repo_datalist = DataListRepo()
repo_project = ProjectRepo()

@bp.route('/insertdatalist', methods=['POST'])
def insertDataList():
    """预插入一条 t_datalist 记录（此时文件还没传上 MinIO，地址可为空）。

    body: JSON，字段与 t_datalist 列名一致，均可选；不传的字段使用示例 SQL 默认值。
    这里只建记录、不建任务：没有 objectKey 分派不出有效任务参数，
    调 /updatedatalist 补上地址时才会创建任务链。
    """
    data = None
    code = 1
    message = ""
    try:
        payload = request.get_json(silent=True) or {}
        datalist_id, full_sql = repo_datalist.insert_datalist(payload)
        logging.info("[DB %s] %s", repo_datalist.db_target(), full_sql)
        data = {"datalistId": datalist_id}
        code = 0
    except Exception as e:
        message = str(e)
        logging.info(message)
    return {
        "code": code,
        "data": data,
        "message": message
    }

@bp.route('/checkfilename', methods=['POST'])
def checkFileName():
    """检查同一部门下文件名称是否重复（不区分项目）。

    body: {"ownerDepartment": "...", "c_wenjianmingcheng": "..."}
    重复返回 code=-1001，不重复返回 code=0。
    具体业务实现见 app/repos/datalist_repo.py。

    为什么保留这个独立的查重接口（不直接用 /checkandinsert 合并接口替代）：
    前端在 file-added（用户刚选中文件、还没点“上传”）时就调用本接口做前置校验，
    用于决定是否禁用上传按钮；而真正入库（POST /insertdatalist）发生在用户点“上传”时。
    两者时机与语义不同：查重是“预检查”，插入是“真正建记录”。
    若改用 /checkandinsert 做前置查重，由于它内部“查重即插入”，
    用户只要选一个没上传过的文件、还没点上传，就会被立刻插入一条记录，
    造成未上传先入库的脏数据（只能靠 deletedatalist 事后兜底删除）。
    此外前端 Uppy 的 onBeforeUpload 是同步钩子、不 await Promise，
    也无法在上传前 await 合并接口来拦截。因此查重与插入必须拆开、分两个时机调用。
    """
    data = None
    code = 1
    message = ""
    try:
        payload = request.get_json(silent=True) or {}
        owner_department = payload.get('ownerDepartment')
        filename = payload.get('c_wenjianmingcheng')
        exists = repo_datalist.exists_by_dept_and_name(owner_department, filename)
        data = {"exists": exists}
        code = -1001 if exists else 0
        if exists:
            message = "同一部门下文件名称已存在"
    except Exception as e:
        message = str(e)
        logging.info(message)
    return {
        "code": code,
        "data": data,
        "message": message
    }

@bp.route('/checkandinsert', methods=['POST'])
def checkAndInsert():
    """合并 checkfilename + insertdatalist：先查重，同部门同名(isDeleted=0、不区分项目)不重复才插入。

    body: 与 insertdatalist 相同（字段均可选，走示例默认值）。
    重复返回 code=-1001 + message；插入成功返回 code=0 + data.datalistId。
    原有 /checkfilename 与 /insertdatalist 接口不受影响。
    业务实现见 app/repos/datalist_repo.py。
    """
    data = None
    code = 1
    message = ""
    try:
        payload = request.get_json(silent=True) or {}
        code, datalist_id, full_sql, exists = repo_datalist.check_then_insert(payload)
        if exists:
            message = "同一部门下文件名称已存在"
        else:
            logging.info("[DB %s] %s", repo_datalist.db_target(), full_sql)
            data = {"datalistId": datalist_id}
    except Exception as e:
        code = 1
        message = str(e)
        logging.info(message)
    return {
        "code": code,
        "data": data,
        "message": message
    }

@bp.route('/updatedatalist', methods=['POST'])
def updateDataList():
    """按 部门 + 项目 + 文件名 更新 t_datalist，并在地址填好后创建处理任务。

    上传流程：先 /insertdatalist 插记录（地址为空）→ 前端传完 MinIO →
    调这里补 c_fileLocationMinio / c_wenjianquanlujing。更新提交后，
    后台线程按文件后缀建任务链并立即跑一轮；任务进度用 GET /other/jobs?datalistId= 查。

    定位优先级：传了 datalistId 就按它精确定位（insert 返回值，推荐）；
    没传则回退 ownerDepartment / c_suoshuxiangmu / c_wenjianmingcheng 三元组，兼容旧调用方。
    其余键视为要更新的业务字段（仅白名单列生效，见 datalist_repo.UPDATABLE_FIELDS）。
    c_fileLocationMinio 由后端按 c_wenjianquanlujing 自动生成签名，前端无需再传；
    文件大小/时长（c_wenjiandaxiao/c_shujushichang/c_wenjianshichang）由其它程序提供，本接口忽略。
    可选 c_bucket / c_objectkey 显式指定 MinIO 位置，不传则从上面两列解析。
    data = {"affected": 更新条数, "datalistId": ...}；jobs 异步创建，不在这里返回。
    重复调用不会重复建任务（jobId 由分派维度算 md5，uk_jobId 幂等）。
    """
    data = None
    code = 1
    message = ""
    try:
        payload = request.get_json(silent=True) or {}
        affected, datalist_id, download_url = repo_datalist.update_datalist_with_dispatch(payload)
        data = {"affected": affected, "datalistId": datalist_id, "downloadUrl": download_url}
        code = 0
    except Exception as e:
        message = str(e)
        logging.info(message)
    return {
        "code": code,
        "data": data,
        "message": message
    }

@bp.route('/deletedatalist', methods=['POST'])
def deleteDataList():
    """逻辑删除 t_datalist 记录（isDeleted 置 1）。

    优先按 datalistId 精确定位（insert 返回值，推荐）；不传则回退
    部门 + 文件名 + 项目 三元组，兼容旧调用方。
    body: {"datalistId": "..."} 或 {"ownerDepartment": "...", "c_wenjianmingcheng": "...", "c_suoshuxiangmu": "..."}
    data.affected 为实际删除条数。业务实现见 app/repos/datalist_repo.py。
    """
    data = None
    code = 1
    message = ""
    try:
        payload = request.get_json(silent=True) or {}
        datalist_id = payload.get('datalistId')
        if datalist_id:
            affected = repo_datalist.delete_by_datalist_id(datalist_id)
        else:
            owner_department = payload.get('ownerDepartment')
            filename = payload.get('c_wenjianmingcheng')
            project = payload.get('c_suoshuxiangmu')
            affected = repo_datalist.delete_by_dept_name_project(
                owner_department, filename, project)
        data = {"affected": affected}
        code = 0
    except Exception as e:
        message = str(e)
        logging.info(message)
    return {
        "code": code,
        "data": data,
        "message": message
    }

@bp.route('/getprojectsbydept', methods=['GET', 'POST'])
@parse_params
def getProjectsByDept():
    """根据部门 id 查询未删除的项目列表（xiangmuliebiaoId + c_xiangmumingcheng）。

    参数：ownerDepartment（部门 id，必填）。只查 isDeleted=0 的记录。
    支持 GET query 与 POST json/form。业务实现见 app/repos/project_repo.py。
    """
    data = None
    code = 1
    message = ""
    try:
        owner_department = request.params.get('ownerDepartment')
        data = repo_project.get_projects_by_dept(owner_department)
        code = 0
    except Exception as e:
        message = str(e)
        logging.info(message)
    return {
        "code": code,
        "data": data,
        "message": message
    }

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


# ---------------- 大文件上传：预签名直连 MinIO（签名/会话管理走后端，字节直传） ----------------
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


@bp.route('/sync-caijiyuan1', methods=['POST'])
def sync_caijiyuan1():
    """同步「采集人员表 -> 主表采集员1」：传 parentId 只同步该任务，不传则全量同步。"""
    from app.utils.caijiyuan1_sync import sync_one, sync_all
    try:
        data = request.get_json(silent=True) or {}
        parent_id = str(data.get('parentId') or request.values.get('parentId') or '').strip()
        return {'code': 0, 'data': sync_one(parent_id) if parent_id else sync_all(), 'message': ''}
    except Exception as e:
        return {'code': 1, 'data': None, 'message': str(e)}
