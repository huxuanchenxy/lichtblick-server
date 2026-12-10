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

def run_convert_task():  
    # tasks_running = repoOther.get_tasks_running()
    tasks_running = repoOther.get_convert_task_by_status(ConvertStatus.PROCESSING)
    
    num = len(tasks_running)
    if num > 1:
        logging.info(f"有{num}个转换任务正在运行。。。")
        return
    tasks_pendding = repoOther.get_convert_task_by_status(ConvertStatus.PENDDING)
    
    tasks = tasks_pendding[:3]
    for task in tasks:
        # taskid, fileid, c_fileLocationMinio, tasktype, c_renwuzhuangtai, deviceid = task
        shujuchulirenwuId, c_renwuleixing, c_wenjianid = task
        data_file = repoOther.get_convert_file_by_fileId(c_wenjianid)
        if data_file is None:
            logging.info(f"没有找到文件：{c_wenjianid}，跳过此文件")
            continue
        
        # deviceid = ""
        c_fileLocationMinio, deviceid = data_file

        data = repoOther.get_deviceId_by_fileId(c_wenjianid)
        
        if data:
            c_jiqirenshebei, caijirenwuId,c_renwumingcheng = data[0]
            deviceid = c_jiqirenshebei

        if deviceid == "":
            logging.warning(f"数据：{c_wenjianid}没有找到关联的任务，使用默认机器人配置")

        url = json.loads(c_fileLocationMinio)[0]['url']
        bucket_name , object_name = parse_minio_url(url)
        params = {
            "fileid": c_wenjianid,
            "userid": '',
            "taskid": shujuchulirenwuId,
            "deviceid": deviceid,
            "bucket_name": bucket_name,
            "object_name": object_name,
            "tasktype": c_renwuleixing
        }
        mcap_convert(params)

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
    tasks_running = repoOther.get_quality_task_by_status(QualityStatus.PROCESSING)
    max_running = 3
    num = len(tasks_running)
    if num >= max_running:
        logging.info(f"有{num}个质检任务正在运行。。。")
        return
    tasks_pendding = repoOther.get_quality_task_by_status(QualityStatus.UNCHECK)
    num_process = max_running - num
    tasks = tasks_pendding[:num_process]
    
    for task in tasks:
        datalistId, c_fileLocationMinio, = task
        url = json.loads(c_fileLocationMinio)[0]['url']
        bucket_name , object_name = parse_minio_url(url)
        params = {
            "fileid": datalistId,
            "bucket_name": bucket_name,
            "object_name": object_name,
        }
        macp_quality(params)

def run(app):
    
    period = app.config.get('TASK_PERIOD', 60)
    schedule.every(period).seconds.do(run_convert_task)
    schedule.every(period).seconds.do(run_merge_task)
    schedule.every(period).seconds.do(run_quality_task)
    logging.info(f"定时任务已启动, 每分钟运行一次转换任务")
    while True:
        with app.app_context():
            schedule.run_pending()
        time.sleep(1)

def start_schedule(app):
    t1 = threading.Thread(target=run, args=(app,), daemon=True)
    t1.start()
    

