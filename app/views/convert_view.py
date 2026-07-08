import json
import logging
import time
import threading

from flask import request
from flask import Blueprint
from flask import current_app

from app.repos import AnnonationRepoNew, OtherRepo

from app.utils.utils import parse_params, parse_minio_url
from app.converter.mcap_converter import mcap_convert
from app.schedule.convert_task import run_convert_task, run_merge_task, run_quality_task
from app.converter.lerobot_merge import merge_lerobot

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

@bp.route('/start_quality', methods=['GET'])
def start_quality_task():
    code = 1
    message = ""
    try:
        app = current_app._get_current_object()
        t1 = threading.Thread(target=_run_quality_task, args=(app, ))
        t1.start()
        code = 0
    except Exception as e:
        message = str(e)

    return {
        "code": code,
        "message": message
    }

def _run_convert_task(app):
    with app.app_context():
        run_convert_task()

def _run_merge_task(app):
    with app.app_context():
        run_merge_task()

def _run_quality_task(app):
    with app.app_context():
        run_quality_task()


