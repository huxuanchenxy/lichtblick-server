import json
import logging
import time
from datetime import datetime
import uuid

from flask import request
from flask import Blueprint
from sqlalchemy.inspection import inspect

from app.models import AnnonationNew
from app.repos import AnnonationRepoNew

from app.utils.utils import parse_params, models_to_json, model_to_dict, create_annotation_json

bp = Blueprint('annonation', __name__, url_prefix='/annonation')

repo = AnnonationRepoNew()


@bp.route('/get', methods=['GET', "POST"])
@parse_params
def get():
    fileid = request.params.get('fileid', '')
    data = None
    code = 1
    message = ""
    try:
        data = repo.get_by_fileid(fileid)
        code = 0
    except Exception as e:
        message = str(e)
    
    return {
        "code": code,
        "data": models_to_json(data),
        "message": message
    }

@bp.route('/get_json', methods=['GET', "POST"])
@parse_params
def get_json():
    fileid = request.params.get('fileid', '')
    code = 1
    message = ""
    try:
        json_data = create_annotation_json(fileid)
        code = 0
    except Exception as e:
        message = str(e)
    
    return {
        "code": code,
        "data": json_data,
        "message": message
    }

@bp.route('/add', methods=['GET', "POST"])
@parse_params
def addAnnonation():
    data = AnnonationNew()
    data.fileid = request.params.get('fileid', '')
    data.starttime = request.params.get('starttime', '')
    data.endtime = request.params.get('endtime', '')
    data.skill = request.params.get('skill', '')
    data.objecta = request.params.get('objecta', None)
    data.objectb = request.params.get('objectb', None)
    data.description = request.params.get('description', '')
    data.description_zh = request.params.get('description_zh', '')
    data.stepId = request.params.get('stepId', '')
    # data.attempts = request.params.get('attempts', '')
    # data.username = request.params.get('username', '')
    guid = uuid.uuid4().hex
    data.shujubiaozhuId = f"0001015-{guid}"
    data.createdOn = datetime.now()
    data.createdBy = request.params.get('username', '')
    # breakpoint()

    code = 1
    message = ""
    try:
        repo.Insert(data)
        code = 0
    except Exception as e:
        message = str(e)
    
    return {
        "code": code,
        "data": model_to_dict(data),
        "message": message
    }

@bp.route('/update', methods=['GET', "POST"])
@parse_params
def update():
    id = request.params.get('id', '')
    
    data = {
        "fileid": request.params.get('fileid', ''),
        "starttime": request.params.get('starttime', ''),
        "endtime": request.params.get('endtime', ''),
        "skill": request.params.get('skill', ''),
        "objecta": request.params.get('objecta', ''),
        "objectb": request.params.get('objectb', ''),
        "description": request.params.get('description', ''),
        "description_zh": request.params.get('description_zh', ''),
        "stepId": request.params.get('stepId', ''),
        "modifiedOn": datetime.now(),
        "modifiedBy": request.params.get('username', '')
    }
    
    code = 1
    message = ""
    try:
        result = repo.update(id, data)
        code = 0
    except Exception as e:
        message = str(e)
    
    return {
        "code": code,
        "data": result,
        "message": message
    }

@bp.route('/delete', methods=['GET', "POST"])
@parse_params
def delete():
    id = request.params.get('id', '')
    code = 1
    message = ""
    try:
        result = repo.delete(id)
        code = 0
    except Exception as e:
        message = str(e)
    
    return {
        "code": code,
        "data": result,
        "message": message
    }

@bp.route('/updateQuality', methods=['GET', "POST"])
@parse_params
def updateQuality():
    id = request.params.get('id', '')
    
    data = {
        "quality": request.params.get('quality', 0),
    }
    
    code = 1
    message = ""
    try:
        result = repo.update(id, data)
        code = 0
    except Exception as e:
        message = str(e)
    
    return {
        "code": code,
        "data": result,
        "message": message
    }