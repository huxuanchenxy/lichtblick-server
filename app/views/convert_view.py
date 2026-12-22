import json
import logging
import os, datetime

from flask import request, stream_with_context, Response
from flask import Blueprint
from flask import current_app
from app.constants import TaskType, JobStatus, JobType
from app.repos.job_repo import JobRepo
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
    """立即触发一轮统一任务调度（合并已并入 t_shujujob / MergeJob）。"""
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

def _source_of(datalist_id) -> dict:
    """把 datalistId 解析成合并输入：取该数据已成功的 LeRobot 产物。

    合并吃的是 convert 产出的 tar.gz，所以只认 status=3 且 jobKind=lerobot
    的 convert 任务；找不到就提示用户先转换。
    同一条数据可能导出过多版（重新导出会复用同一 jobId、改成功的产物），
    这里取**最新一次成功**的产物；返回里带 convertJobId + convertedOn，
    供导出页判断「这条合并用的是不是新产物」（旧产物合并出来的结果可能过期）。
    """
    from app.constants import JobStatus, JobType
    from app.repos import DataListRepo, JobRepo

    best = None
    latest_on = None
    for job in JobRepo().list_by_datalist(datalist_id):
        if (job.get("jobType") == JobType.CONVERT
                and job.get("jobKind") == "lerobot"
                and int(job.get("status") or 0) == int(JobStatus.SUCCESS)
                and job.get("artifact")):
            # 重新导出复用原 jobId、只改 modifiedOn，所以「最新」按完成时间比，
            # 不能靠遍历顺序（list_by_datalist 按 createdOn 排）。
            done_on = str(job.get("modifiedOn") or "")
            if best is None or done_on >= str(latest_on or ""):
                best, latest_on = job, done_on
    if not best:
        raise ValueError(f"数据 {datalist_id} 还没有可用的 LeRobot 转换结果，请先转换")

    filename = (best.get("jobParams") or {}).get("filename")
    if not filename:
        # 老任务可能没存 filename，查一下 t_datalist 兜底（失败不影响合并）
        try:
            filename = DataListRepo().get_by_id(datalist_id).get("c_wenjianmingcheng")
        except Exception:
            filename = None
    return {"datalistId": datalist_id,
            "filename": filename,
            "bucket": best.get("bucket"),
            "objectKey": best["artifact"]["objectKey"],
            "convertJobId": best.get("jobId"),
            "convertedOn": best.get("modifiedOn")}


@bp.route('/merge', methods=['POST'])
def dispatch_merge_task():
    """前端点按钮合并：把多个已转换好的 LeRobot 数据集合成一个。

    body: {"datalistIds": ["0001003-xxx", "0001003-yyy"]}  至少两个
    返回 data = {"jobId","jobType","jobKind","created"}，进度用 GET /other/jobs 查。
    去重维度含各源产物 objectKey：同一组、同一版产物重复点幂等（created=false）；
    某个源重新导出过（产物变了）再点会得到新记录，旧合并记录仍保留。
    """
    data = None
    code = 1
    message = ""
    try:
        payload = request.get_json(silent=True) or {}
        datalist_ids = payload.get("datalistIds") or []
        if not isinstance(datalist_ids, list):
            raise ValueError("datalistIds 必须是数组")
        # 去重但保持顺序，避免同一数据合并两次
        seen = set()
        ids = [i for i in datalist_ids if i and not (i in seen or seen.add(i))]
        if len(ids) < 2:
            raise ValueError("合并至少需要两个数据")

        from app.services.dispatcher import Dispatcher

        sources = [_source_of(i) for i in ids]
        data = Dispatcher().dispatch_merge(sources=sources, commit=True)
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


def _convert_item(datalist_id) -> dict:
    """把一个 datalistId 解析成 convert 的输入参数。"""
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
    """前端点按钮导出：为一个或多个数据创建 convert 任务（LeRobot 或 HDF5）。

    body: {"datalistId": "0001003-xxx", "taskType": 2}                   单个
          {"datalistIds": ["0001003-xxx", "0001003-yyy"], "taskType": 2} 多个
          taskType: 2=LeRobot，3=HDF5；不传默认 2。
          reexport: true  已导出过的数据重新导出（见下）

    传多个时这些 convert 打同一个 batchId，全部成功后由调度器自动建 merge。
    返回 data：
      单个 -> {"jobId","jobType","jobKind","dependsOn","reexported": bool}
      多个 -> {"batchId", "jobs": [...], "merge": "全部成功后会在这组里自动触发"}
      exported=true -> 该数据已有成功的导出，不建新任务：
                     {"exported": true, "jobId","jobType","taskType","artifact":{...}}
    同一个数据的同种导出幂等，重复提交复用原任务。
    导出页的复用/重新导出：
      - 已有成功产物时默认不重复转换，直接返回 exported=true + 现签链接；
      - reexport=true 则把原任务改回待处理重跑（jobId 不变，仍幂等）。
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

        repo_job = JobRepo()
        reexport = bool(payload.get("reexport"))
        if len(ids) == 1:
            done = repo_job.current_export(ids[0], task_type)
            display = "、".join(done.get("sourceNames") or []) if done else ids[0]
            if done and int(done.get("status") or 0) == int(JobStatus.SUCCESS) and not reexport:
                data = {
                    "exported": True,
                    "jobId": done["jobId"],
                    "jobType": done["jobType"],
                    "jobKind": done.get("jobKind"),
                    "taskType": done.get("taskType") or task_type,
                    "artifact": done.get("artifact"),
                }
                logging.info(f"数据 {display} 已有成功的导出，直接复用：{done['jobId']}")
                return {"code": 0, "data": data, "message": ""}
            job_id = repo_job.reset_for_reexport(ids[0], JobType.CONVERT, task_type)
            if reexport and job_id:
                data = {"jobId": job_id, "jobType": JobType.CONVERT,
                        "jobKind": {int(TaskType.LEROBOT): "lerobot",
                                    int(TaskType.HDF5): "hdf5"}[task_type],
                        "dependsOn": None, "reexported": True}
                logging.info(f"数据 {display} 重新导出，任务改回待处理：{job_id}")
                tick_async(current_app._get_current_object())
                return {"code": 0, "data": data, "message": ""}

        from app.services.dispatcher import Dispatcher

        dispatcher = Dispatcher()
        items = [_convert_item(i) for i in ids]
        if len(items) == 1:
            data = dispatcher.dispatch_convert(
                datalist_id=items[0]["datalistId"],
                base_params=items[0],
                task_type=task_type,
                commit=True,
            )
        else:
            result = dispatcher.dispatch_convert_batch(items, task_type=task_type, commit=True)
            result["merge"] = "这一组 convert 全部成功后会自动触发合并"
            data = result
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
