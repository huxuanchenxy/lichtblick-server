import threading
import schedule
import time
import logging
import json
from urllib.parse import urlparse

from app.repos import OtherRepo
from app.constants import QualityStatus, ConvertStatus, TaskType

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
    """已由 job_scheduler 的 MergeJob 取代（t_shujujob），保留空实现防止旧引用报错。"""
    logging.info("run_merge_task 已废弃，合并改由 t_shujujob / MergeJob 执行")


def run_quality_task():
    """已由 job_scheduler 的 QualityJob 取代（t_shujujob），保留空实现防止旧引用报错。"""
    logging.info("run_quality_task 已废弃，质检改由 t_shujujob / QualityJob 执行")

def run(app):
    """所有后台任务都已迁到 t_shujujob，本函数保留仅为兼容旧引用。"""
    period = app.config.get('TASK_PERIOD', 60)
    schedule.every(period).seconds.do(run_merge_task)
    logging.info(f"定时任务已启动, 每 {period} 秒运行一次（merge 已迁移，本调度器无实际任务）")
    while True:
        with app.app_context():
            schedule.run_pending()
        time.sleep(1)

def start_schedule(app):
    """已由 app/schedule/job_scheduler.py 取代，保留以免外部引用断裂。"""
    from app.schedule.job_scheduler import start_schedule as _start
    _start(app)
    

