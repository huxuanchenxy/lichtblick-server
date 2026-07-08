import json
import logging
import time
import threading

from flask import request
from flask import Blueprint


from app.models import Options
from app.repos import OtherRepo

from app.utils.utils import parse_params, models_to_json

bp = Blueprint('other', __name__, url_prefix='/other')

repo = OtherRepo()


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
        data = {
            "c_fileLocationMinio": c_fileLocationMinio,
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
