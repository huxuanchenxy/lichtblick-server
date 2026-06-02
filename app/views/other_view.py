import json
import logging
import time
import threading

from flask import request
from flask import Blueprint


from app.models import Options
from app.repos import OtherRepo

from .utils import parse_params, models_to_json

bp = Blueprint('other', __name__, url_prefix='/other')

repo = OtherRepo()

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
