import json
import logging
import time
import threading

from flask import request
from flask import Blueprint
from flask import current_app

from app.repos import AnnonationRepoNew, OtherRepo

from .utils import parse_params, parse_minio_url
from .converter.mcap_converter import mcap_convert
from app.schedule.convert_task import run_convert_task, run_merge_task
from .converter.lerobot_merge import merge_lerobot

bp = Blueprint('task', __name__, url_prefix='/task')

repo = AnnonationRepoNew()
otherRepo = OtherRepo()

@bp.route('/start_convert', methods=['GET'])
def start_convert_task():
    code = 1
    message = ""
    try:
        app = current_app._get_current_object()
        t1 = threading.Thread(target=_run_convert_task, args=(app, ))
        t1.start()
        code = 0
    except Exception as e:
        message = str(e)

    return {
        "code": code,
        "message": message
    }

@bp.route('/start_merge', methods=['GET'])
def start_merge_task():
    code = 1
    message = ""
    try:
        app = current_app._get_current_object()
        t1 = threading.Thread(target=_run_merge_task, args=(app, ))
        t1.start()
        code = 0
    except Exception as e:
        message = str(e)

    return {
        "code": code,
        "message": message
    }

@bp.route('/merge', methods=['GET'])
def start_merge():
    code = 1
    message = ""
    try:
        fileIds = ['0001003-d20128c03b9b4f3cbe462c5f1361c50d', '0001003-5369dba42ae8419c86421116baedd7f1']
        list = otherRepo.get_converted_by_fileIds(fileIds)
        if len(list) < 2:
            return {
                "code": 1,
                "message": "文件数小于2个"
            }
        files = []
        for item in list:
            mdDatalistId, c_wenjianweizhi, createdOn = item
            url = json.loads(c_wenjianweizhi)[0]['url']
            bucket_name , object_name = parse_minio_url(url)
            files.append((bucket_name , object_name))
        params = {
            "files": files
        }
        app = current_app._get_current_object()
        t1 = threading.Thread(target=_run_lerobot_merge, args=(app, params))
        t1.start()
        code = 0
    except Exception as e:
        message = str(e)

    return {
        "code": code,
        "message": message
    }

@bp.route('/lerobot', methods=['GET', "POST"])
@parse_params
def lerobot():
    # fileid = request.params.get('fileid', '')
    # fileMinPath = request.params.get('fileMinPath', '')
    # bucket_name = request.params.get('bucket_name', '')
    # object_name = request.params.get('object_name', '')
    # taskid = request.params.get('taskid', '')
    # userid = request.params.get('userid', '')
    # deviceid = request.params.get('deviceid', '')
    # 1--转成MCAP，2--转为Lerobot,3--数据清洗
    tasktype = request.params.get('tasktype', '')
    srcType = request.params.get('srcType', '')
    code = 1
    message = ""
    try:
        # json_data = create_annotation_json(fileid)
        app = current_app._get_current_object()
        # 创建线程
        params = {
            "fileid": request.params.get('fileid', ''),
            "userid": request.params.get('userid', ''),
            "taskid": request.params.get('taskid', ''),
            "deviceid": request.params.get('deviceid', ''),
            "bucket_name": request.params.get('bucket_name', ''),
            "object_name": request.params.get('object_name', ''),
            "tasktype": request.params.get('tasktype', 2)
        }
        t1 = threading.Thread(target=convert, args=(app, params))
        t1.start()
        
        code = 0
    except Exception as e:
        message = str(e)
    
    return {
        "code": code,
        "message": message
    }

def _run_lerobot_merge(app, params):
    with app.app_context():
        merge_lerobot(params)

def _run_convert_task(app):
    with app.app_context():
        run_convert_task()

def _run_merge_task(app):
    with app.app_context():
        run_merge_task()

def convert(app, params):
    with app.app_context():
        mcap_convert(params)

