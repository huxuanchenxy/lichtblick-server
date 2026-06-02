import json
import logging
import time
import threading

from flask import request
from flask import Blueprint
from flask import current_app

from app.repos import AnnonationRepoNew
from .utils import parse_params, create_annotation_json
from .converter.mcap_converter import mcap_convert

bp = Blueprint('convert', __name__, url_prefix='/convert')

repo = AnnonationRepoNew()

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

def convert(app, params):
    with app.app_context():
        mcap_convert(params)

