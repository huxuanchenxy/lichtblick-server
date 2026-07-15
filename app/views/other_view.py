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
        print(data_list);
        repo.insert_task(data_list)
        
        # for item in data_list:
        #     #print(item["userid"], item["fileid"],item["tasktype"])
        #     # userid= item["userid"]
        #     # fileid= item["fileid"]
        #     # tasktype =  item["tasktype"]
        #     repo.insert_task(item)
        #     pass;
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
        data = repo.get_Steps(taskId)
        v_data = []
        for item in data:
            c_renwumingcheng, c_caijidongzuo, caijibuzhouId, c_buzhoumiaoshu = item
            v_data.append({
                "c_renwumingcheng": c_renwumingcheng,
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
