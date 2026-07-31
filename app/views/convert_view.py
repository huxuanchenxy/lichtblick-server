import json
import logging
import os, datetime
import threading

from flask import request, stream_with_context, Response
from flask import Blueprint
from flask import current_app
import zipfile
import tempfile
from app.repos import AnnonationRepoNew, OtherRepo

from app.utils.utils import parse_params, parse_minio_url
from app.converter.mcap_converter import mcap_convert
from app.schedule.convert_task import run_convert_task, run_merge_task, run_quality_task
from app.converter.lerobot_merge import merge_lerobot
from app.utils.download_minio import download_stream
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



@bp.route('/download', methods=['GET', "POST"])
@parse_params
def download_multiple_files_stream():
    """
    流式下载多个文件（使用流式响应，节省内存）
    """

    fileids = request.params.get('fileids', '')
    fileids = ""
    # data = request.json
    # bucket_name = data.get('bucket')
    # file_list = data.get('files', [])
    # zip_name = data.get('zip_name', f'files_{datetime.now().strftime("%Y%m%d_%H%M%S")}.zip')
    file_list = [
                    ("uav", "0000022-dabe42753220448eb8bf6e68360b407d/39a642fcb47c47a3adc831148c37c0f1.mcap"),
                    ("uav", "0000022-00000000000000000000000000000001/mcap_0720.mcap")
                ]
    
    @stream_with_context
    def generate_zip_stream():
        
        # 创建临时 ZIP 文件
        with tempfile.NamedTemporaryFile(delete=False, suffix='.zip') as tmp_file:
            tmp_path = tmp_file.name
        
        try:
            # 创建 ZIP 文件
            with zipfile.ZipFile(tmp_path, 'w', zipfile.ZIP_DEFLATED) as zip_file:
                for file_info in file_list:
                    bucket_name, object_name = file_info
                    display_name = object_name.split('/')[-1]

                    try:
                        response = download_stream(bucket_name, object_name)
                        
                        def file_generator():
                            while True:
                                chunk = response.read(8192)
                                if not chunk:
                                    break
                                yield chunk
                        
                        # 添加到 ZIP（流式）
                        zip_file.write_iter(display_name, file_generator())

                        logging.info(f"已添加: {display_name}")
                    except Exception as e:
                        logging.error(f"处理失败: {object_name}, 错误: {e}")
                    
            for chunk in zip_file:
                yield chunk
        finally:
            # 清理临时文件
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
    zip_name = f'files_{datetime.now().strftime("%Y%m%d_%H%M%S")}.zip'
    return Response(
        generate_zip_stream(),
        mimetype='application/zip',
        headers={
            'Content-Disposition': f'attachment; filename="{zip_name}"',
            'Content-Type': 'application/zip'
        }
    )
