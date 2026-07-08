import json

from flask import request
from functools import wraps
from sqlalchemy.inspection import inspect
from urllib.parse import urlparse

import logging
from app.repos import AnnonationRepoNew
from app.repos import OtherRepo

repoAnno = AnnonationRepoNew()
repoOther = OtherRepo()
def parse_params(func):
    """装饰器：自动合并 GET 和 POST 参数到 request.params"""
    @wraps(func)
    def wrapper(*args, **kwargs):
        params = {}
        
        # 合并 GET 参数
        params.update(request.args.to_dict())
        
        # 合并 POST 参数
        if request.method == 'POST':
            if request.is_json:
                params.update(request.json or {})
            else:
                params.update(request.form.to_dict())
        
        request.params = params
        return func(*args, **kwargs)
    return wrapper

def model_to_dict(obj):
    """将 SQLAlchemy 对象转换为字典"""
    return {c.key: getattr(obj, c.key) for c in inspect(obj).mapper.column_attrs}

def models_to_json(model_list):
    """模型列表转JSON字符串"""
    if not model_list:
        return '[]'
    
    dict_list = [model_to_dict(model) for model in model_list]
    return dict_list

def create_annotation_json(fileid):
    data = repoAnno.get_by_fileid(fileid)
    task = repoOther.get_task_of_episode(fileid)
    task_desc = ""
    if task is not None:
        task_desc = task[-1];
    
    marks = []
    for item in data:
        marks.append({
            "skill": item.skill,
            "objecta": item.objecta,
            "objectb": item.objectb,
            "options": [],
            "description": item.description,
            "description_zh": item.description_zh,
            "start_timestamp": item.starttime,
            "end_timestamp": item.endtime,
        })
    json_data = {
        "robot_name": "",
        "robot_company": "",
        "task": task_desc,
        "marks": marks
    }
    return json_data

def get_default_config():
    config = {
        'robot_type': 'custom_robot',
        'sampling_freq': 30,  # 30 Hz
        'min_episode_length': 10,  # 最少帧数
        'image_width': 640,
        'image_height': 480,
        
        # Topic 映射
        'state_topic': 'io_teleop/joint_states',
        'state_msg_type': 'joint_state',
        'state_msg_fields': ['position'],

        'action_topic': 'io_teleop/joint_cmd',
        'action_msg_type': 'joint_state',
        'action_msg_fields': ['position'],
        
        # 相机配置
        'cameras': [
            {
                'name': 'ob_camera_01',
                'topic': '/ob_camera_01/color/image_raw/compressed'
            },
            {
                'name': 'ob_camera_02',
                'topic': '/ob_camera_02/color/image_raw/compressed'
            },
            {
                'name': 'ob_camera_03',
                'topic': '/ob_camera_03/color/image_raw/compressed'
            },
            {
                'name': 'ob_camera_04',
                'topic': '/ob_camera_04/color/image_raw/compressed'
            }
        ]
    }
    return config

def create_robot_config(deviceid):
    # return get_default_config()
    config = None
    if deviceid:
        config = repoOther.get_device_config(deviceid)
    
    if config is None:
        logging.info(f"没有找到设备: {deviceid}配置文件，使用默认配置")
        config = get_default_config()
    
    return config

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