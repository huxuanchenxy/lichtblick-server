import threading
import schedule
import time
import logging
import json
from urllib.parse import urlparse

from app.repos import OtherRepo
from app.converter.mcap_converter import mcap_convert
from app.converter.lerobot_merge import merge_lerobot
from app.constants import QualityStatus, ConvertStatus, TaskType
from app.quality.mcap_quality import macp_quality

repoOther = OtherRepo()

def parse_minio_url(url):
    """
    从 MinIO 的 URL 中解析出桶名和对象名。
    """
    parsed = urlparse(url)
    # 去除开头的 '/'
    path = parsed.path.lstrip('/')
    
    # 按 '/' 分割路径
    parts = path.split('/')
    
    if not parts:
        return None, None
    
    # 第一个部分就是桶名
    bucket_name = parts[0]
    # 剩余部分重新组合成对象名
    object_name = '/'.join(parts[1:]) if len(parts) > 1 else ''
    
    return bucket_name, object_name

def run_merge_task():
    tasks_running = repoOther.get_merge_task_by_status(2)
    num = len(tasks_running)
    if num > 1:
        logging.info(f"有{num}个合并任务正在运行。。。")
        return
    tasks_pendding = repoOther.get_merge_task_by_status(1)
    tasks = tasks_pendding[:1]
    for task in tasks:
        taskId, = task
        data = repoOther.get_merge_files_by_id(taskId)
        
        fileIds = []
        for item in data:
            _, fileId = item
            fileIds.append(fileId)
        
        list = repoOther.get_converted_by_fileIds(fileIds, TaskType.LEROBOT.value)
        if len(list) < 2:
            logging.info("合并任务要两个以上的文件。。。")
            continue
        files = []
        for item in list:
            mdDatalistId, c_wenjianweizhi, createdOn = item
            url = json.loads(c_wenjianweizhi)[0]['url']
            bucket_name , object_name = parse_minio_url(url)
            files.append((bucket_name , object_name, mdDatalistId))
        params = {
            "files": files,
            "taskId": taskId,
        }
        merge_lerobot(params)


def run_quality_task():
    """已由 job_scheduler 的 QualityJob 取代（t_shujujob），保留空实现防止旧引用报错。"""
    logging.info("run_quality_task 已废弃，质检改由 t_shujujob / QualityJob 执行")

def run(app):
    """合并任务仍由 t_shujuhebingrenwu 承载，暂由 job_scheduler 调度调用。"""
    period = app.config.get('TASK_PERIOD', 60)
    schedule.every(period).seconds.do(run_merge_task)
    logging.info(f"定时任务已启动, 每 {period} 秒运行一次合并任务")
    while True:
        with app.app_context():
            schedule.run_pending()
        time.sleep(1)

def start_schedule(app):
    """已由 app/schedule/job_scheduler.py 取代，保留以免外部引用断裂。"""
    from app.schedule.job_scheduler import start_schedule as _start
    _start(app)
    

