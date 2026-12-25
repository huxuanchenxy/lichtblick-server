import json
import logging
import os, datetime

from flask import request, stream_with_context, Response
from flask import Blueprint
from flask import current_app
from app.constants import TaskType
from app.schedule.job_scheduler import tick_async
import zipfile
import tempfile
from app.repos import AnnonationRepoNew, OtherRepo

from app.utils.utils import parse_params, parse_minio_url
from app.converter.mcap_converter import mcap_convert
from app.utils.download_minio import download_stream
bp = Blueprint('task', __name__, url_prefix='/task')

repo = AnnonationRepoNew()
otherRepo = OtherRepo()

@bp.route('/start_convert', methods=['GET'])
def start_convert_task():
    """立即触发一轮统一任务调度（不再扫描老表 t_shujuchulirenwu）。"""
    code = 1
    message = ""
    try:
        from flask import current_app
        from app.schedule.job_scheduler import tick_async
        tick_async(current_app._get_current_object())
        code = 0
    except Exception as e:
        message = str(e)

    return {
        "code": code,
        "message": message
    }

@bp.route('/start_merge', methods=['GET'])
def start_merge_task():
    """立即触发一轮统一任务调度（所有任务都在 t_shujujob 里排队）。"""
    code = 1
    message = ""
    try:
        tick_async(current_app._get_current_object())
        code = 0
    except Exception as e:
        message = str(e)

    return {
        "code": code,
        "message": message
    }

@bp.route('/start_quality', methods=['GET'])
def start_quality_task():
    """立即触发一轮统一任务调度（质检已并入 t_shujujob）。"""
    code = 1
    message = ""
    try:
        from flask import current_app
        from app.schedule.job_scheduler import tick_async
        tick_async(current_app._get_current_object())
        code = 0
    except Exception as e:
        message = str(e)

    return {
        "code": code,
        "message": message
    }


def _convert_item(datalist_id) -> dict:
    """把一个 datalistId 解析成导出（batch）的输入参数。"""
    from app.repos import DataListRepo

    bucket, object_key, filename, row = \
        DataListRepo().resolve_location_by_id(datalist_id)
    if not bucket or not object_key:
        raise ValueError(f"数据还没有 MinIO 地址：{datalist_id}")
    return {
        "datalistId": datalist_id,
        "bucket": bucket,
        "objectKey": object_key,
        "filename": filename,
        "deviceId": row.get("c_suoshushebei"),
        "userid": row.get("createdBy"),
    }


@bp.route('/convert', methods=['POST'])
def dispatch_convert_task():
    """前端点按钮导出：为一个或多个数据创建 batch 任务（LeRobot 或 HDF5）。

    body: {"datalistId": "0001003-xxx", "taskType": 2}                   单个
          {"datalistIds": ["0001003-xxx", "0001003-yyy"], "taskType": 2} 多个
          taskType: 2=LeRobot，3=HDF5；不传默认 2。

    每次导出都是新建一条任务（jobId 里带本次批次号），不复用上一条、也不再
    判断「这个数据有没有导出过」。已经跑完的旧任务和产物原样保留（在记录里
    按时间排在新记录后面）；还没跑完的旧任务会被标记删除，避免同一数据两个
    任务并行抢同一个产物。

    传一个或多个都建同一种任务（jobType=batch）：多个数据时内部逐个转换再合并，
    最终产物只有一份；不再为每个数据各建一条 convert、也不另建 merge。
    返回 data：{"batchId","jobId","jobType","jobKind","dependsOn","itemCount"}
    进度用 GET /other/jobs 或 GET /other/exports 查。
    """
    data = None
    code = 1
    message = ""
    try:
        payload = request.get_json(silent=True) or {}
        datalist_ids = payload.get("datalistIds")
        if datalist_ids is None:
            datalist_ids = [payload.get("datalistId")]
        if not isinstance(datalist_ids, list):
            raise ValueError("datalistIds 必须是数组")
        # 去重但保持顺序，避免同一数据在同一批里出现两次
        seen = set()
        ids = [i for i in datalist_ids if i and not (i in seen or seen.add(i))]
        if not ids:
            raise ValueError("datalistId 不能为空")
        task_type = int(payload.get("taskType") or TaskType.LEROBOT)

        from app.services.dispatcher import Dispatcher

        dispatcher = Dispatcher()
        items = [_convert_item(i) for i in ids]
        # 单个也走同一条路径：t_shujujob 里永远只有这一条 batch，记录形态不随数量变化
        data = dispatcher.dispatch_convert_batch(items, task_type=task_type, commit=True)
        data["itemCount"] = len(items)
        code = 0
        tick_async(current_app._get_current_object())
    except Exception as e:
        message = str(e)
        logging.info(message)
    return {
        "code": code,
        "data": data,
        "message": message
    }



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
