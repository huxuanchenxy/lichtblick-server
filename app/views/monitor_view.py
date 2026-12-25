# -*- coding: utf-8 -*-
"""监控 / 查看状态类接口。

集中放「只看不改业务数据」的查询口子，前缀仍是 /other，对外 URL 都不变：
  GET  /other/jobs          某文件的处理任务进度（t_shujujob）
  GET  /other/exports       与一组数据相关的导出记录（convert / merge，导出页）
  GET  /other/queue         各类任务队列概况（待处理 / 处理中 / 并发上限）
  GET  /other/joblogs       某个任务的执行日志（t_rizhi）
  GET  /other/getlog        某数据的日志（老接口，t_rizhi，按 shujuid）

写操作（入库、分派、触发调度、上传签名）仍留在 other_view / convert_view。
"""
import logging

from flask import Blueprint, request

from app.constants import JobStatus, TaskType
from app.repos import OtherRepo
from app.repos.job_repo import JobRepo
from app.services.jobs import JobRegistry

bp = Blueprint('monitor_view', __name__, url_prefix='/other')

repo_job = JobRepo()
repo_other = OtherRepo()


@bp.route('/jobs', methods=['GET'])
def getJobs():
    """查询某文件的处理任务进度。

    query: ?datalistId=0001003-xxx
    返回 data = {"datalistId": "...", "jobs": [{"jobId","jobType","dependsOn","status",...}]}
    status: 1 待处理 2 处理中 3 成功 4 失败 5 取消
    """
    data = None
    code = 1
    message = ""
    try:
        datalist_id = request.args.get('datalistId')
        if not datalist_id:
            raise ValueError("datalistId 不能为空")
        jobs = repo_job.list_by_datalist(datalist_id)
        data = {"datalistId": datalist_id, "jobs": jobs}
        code = 0
    except Exception as e:
        message = str(e)
    return {
        "code": code,
        "data": data,
        "message": message
    }


@bp.route('/queue', methods=['GET'])
def getQueue():
    """各类任务队列概况：每类的待处理数、处理中数、注册的并发上限。

    返回 data = {"jobs": [{"jobType","pending","running","maxRunning"}], "total": {...}}
    """
    data = None
    code = 1
    message = ""
    try:
        from flask import current_app
        overrides = current_app.config.get('JOB_MAX_RUNNING') or {}

        items = []
        total_pending = total_running = 0
        for job_type, job_impl in JobRegistry.all().items():
            pending = repo_job.count_pending(job_type)
            running = repo_job.count_running(job_type)
            total_pending += pending
            total_running += running
            items.append({
                "jobType": job_type,
                "pending": pending,
                "running": running,
                "maxRunning": int(overrides.get(job_type, job_impl.max_running)),
            })
        data = {
            "jobs": items,
            "total": {
                "pending": total_pending,
                "running": total_running,
                "failed": repo_job.count_by_status(JobStatus.FAILED),
            },
        }
        code = 0
    except Exception as e:
        message = str(e)
        logging.info(message)
    return {
        "code": code,
        "data": data,
        "message": message
    }


@bp.route('/exports', methods=['GET'])
def getExports():
    """导出记录：查与这组数据相关的 convert / merge 记录（导出页用）。

    query: ?datalistIds=a,b,c（也可用重复的 datalistId=a&datalistId=b）
    返回 data：
      {"datalistIds": [...],
       "exports": [{"jobId","jobType","jobKind","taskType","status","errorMessage",
                    "createdOn","sourceIds","artifact":{"objectKey","url"}}],
       "current": {"lerobot": 记录或 null, "hdf5": 记录或 null}}
    status: 1 待处理 2 处理中 3 成功 4 失败 5 取消
    current 是这组里「第一个数据」当前最新的同类型导出，前端据此决定按钮文案；
    artifact.url 每次查询现签，7 天过期问题由后端兜住。
    """
    data = None
    code = 1
    message = ""
    try:
        raw = request.args.getlist('datalistId') + \
              (request.args.get('datalistIds') or '').split(',')
        seen = set()
        ids = [i.strip() for i in raw
               if i and i.strip() and not (i.strip() in seen or seen.add(i.strip()))]
        if not ids:
            raise ValueError("datalistId 不能为空")
        first = ids[0]
        exports = repo_job.list_exports(ids)
        names = repo_job._names(ids)
        data = {
            "datalistIds": ids,
            "names": [names.get(i) or i for i in ids],
            "exports": exports,
            "current": {
                "lerobot": repo_job.current_export(first, int(TaskType.LEROBOT)),
                "hdf5": repo_job.current_export(first, int(TaskType.HDF5)),
            },
        }
        code = 0
    except Exception as e:
        message = str(e)
    return {
        "code": code,
        "data": data,
        "message": message
    }


@bp.route('/joblogs', methods=['GET'])
def getJobLogs():
    """查询某个任务的执行日志（任务跑完时调度器写到 t_rizhi）。

    query 优先级：
      ?jobId=0001018-xxx     按任务精确取（前端每行导出记录点「日志」用这个，
                             不会和同一数据下的其它任务串台，如 convert 和 merge）
      ?datalistId=0001003-xxx 按数据取最近一条（老行为，保留兼容）

    返回 data = 日志文本；按 jobId 查不到时 data 为 null、message 说明原因。
    """
    data = None
    code = 1
    message = ""
    try:
        job_id = request.args.get('jobId')
        if job_id:
            row = repo_other.get_log_by_job_id(job_id)
            if row:
                data = row[0]
                code = 0
            else:
                message = f"任务 {job_id} 暂无日志（可能还没跑完，或日志表未加 c_jobId 列）"
            return {
                "code": code,
                "data": data,
                "message": message
            }

        task_id = request.args.get('datalistId') or request.args.get('taskId')
        if not task_id:
            raise ValueError("jobId 或 datalistId 不能为空")
        row = repo_other.get_LogById(task_id)
        data = row[0] if row else None
        code = 0
    except Exception as e:
        message = str(e)
    return {
        "code": code,
        "data": data,
        "message": message
    }


@bp.route('/getlog', methods=['GET'])
def getLog():
    """老接口：按 shujuid 取一条日志。保留给现有前端，查询逻辑未改。"""
    data = None
    code = 1
    message = ""
    try:
        shujuid = request.args.get('shujuid')
        row = repo_other.get_LogById(shujuid)
        data, = row
        code = 0
    except Exception as e:
        message = str(e)
    return {
        "code": code,
        "data": data,
        "message": message
    }
