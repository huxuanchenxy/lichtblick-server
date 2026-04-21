import json
import logging
import time
import threading

from flask import request
from flask import Blueprint
from functools import wraps
from sqlalchemy.inspection import inspect

from app.models import Options
from app.repos import OtherRepo

bp = Blueprint('other', __name__, url_prefix='/other')

repo = OtherRepo()

def model_to_dict(obj):
    """将 SQLAlchemy 对象转换为字典"""
    return {c.key: getattr(obj, c.key) for c in inspect(obj).mapper.column_attrs}

def models_to_json(model_list):
    """模型列表转JSON字符串"""
    if not model_list:
        return '[]'
    
    dict_list = [model_to_dict(model) for model in model_list]
    return dict_list


@bp.route('/get_objects', methods=['GET'])
def getObjects():
    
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
