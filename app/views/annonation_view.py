import json
import logging
import time
import threading

from flask import request
from flask import Blueprint
from functools import wraps
from sqlalchemy.inspection import inspect

from app.models import Annonation
from app.repos import AnnonationRepo

bp = Blueprint('annonation', __name__, url_prefix='/annonation')

repo = AnnonationRepo()

def model_to_dict(obj):
    """将 SQLAlchemy 对象转换为字典"""
    return {c.key: getattr(obj, c.key) for c in inspect(obj).mapper.column_attrs}

def models_to_json(model_list):
    """模型列表转JSON字符串"""
    if not model_list:
        return '[]'
    
    dict_list = [model_to_dict(model) for model in model_list]
    return dict_list

def parse_params(func):
    """装饰器：自动合并 GET 和 POST 参数到 request.params"""
    @wraps(func)
    def wrapper(*args, **kwargs):
        params = {}
        
        # 合并 GET 参数
        params.update(request.args.to_dict())
        
        # 合并 POST 参数
        if request.method == 'POST':
            if request.is_json:
                params.update(request.json or {})
            else:
                params.update(request.form.to_dict())
        
        request.params = params
        return func(*args, **kwargs)
    return wrapper

@bp.route('/get', methods=['GET', "POST"])
@parse_params
def get():
    fileid = request.params.get('fileid', '')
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

@bp.route('/add', methods=['GET', "POST"])
@parse_params
def addAnnonation():
    data = Annonation()
    data.fileid = request.params.get('fileid', '')
    data.starttime = request.params.get('starttime', '')
    data.endtime = request.params.get('endtime', '')
    data.skill = request.params.get('skill', '')
    data.objecta = request.params.get('objecta', '')
    data.objectb = request.params.get('objectb', '')
    data.description = request.params.get('description', '')
    data.description_zh = request.params.get('description_zh', '')
    data.attempts = request.params.get('attempts', '')
    data.username = request.params.get('username', '')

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
        "attempts": request.params.get('attempts', ''),
        "username": request.params.get('username', '')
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