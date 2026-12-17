import os
import hashlib
from minio import Minio
from minio.error import S3Error
import logging
from pathlib import Path
import tarfile
import json
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

local_cache_dir = "./cache"
from app.extensions import minio_client

def download_file_width_cache(
    bucket_name: str,
    object_name: str,
    force_refresh: bool = False
) -> str:
    """
    异步版本 - 使用线程池下载（适合批量处理）
    """
    from concurrent.futures import ThreadPoolExecutor
    import threading
    
    # 使用锁确保并发下载同一文件时的安全性
    _download_locks = {}
    _lock = threading.Lock()
    
    cache_key = hashlib.md5(f"{bucket_name}/{object_name}".encode()).hexdigest()
    file_name = Path(object_name).name
    # cache_key = cache_key + suffix
    local_file_path = Path(local_cache_dir) / cache_key / file_name
    # file_name = Path(object_name).name
    # suffix = Path(object_name).suffix

    original_filename = Path(local_cache_dir) / bucket_name / object_name
    
    # 双重检查锁定
    if not force_refresh and os.path.exists(local_file_path):
        return local_file_path
    
    # 获取或创建该文件的锁
    with _lock:
        if cache_key not in _download_locks:
            _download_locks[cache_key] = threading.Lock()
        file_lock = _download_locks[cache_key]
    
    with file_lock:
        # 再次检查（可能在等待锁时其他线程已下载）
        if not force_refresh and os.path.exists(local_file_path):
            return local_file_path
        
        os.makedirs(local_cache_dir, exist_ok=True)
        logger.info(f"开始下载文件{original_filename}->{local_file_path}")
        minio_client.fget_object(bucket_name, object_name, local_file_path)

        return local_file_path

def download_lerobot(
    bucket_name: str,
    object_name: str,
    force_refresh: bool = False
) -> str:
    """
    异步版本 - 使用线程池下载（适合批量处理）
    """
    from concurrent.futures import ThreadPoolExecutor
    import threading
    
    # 使用锁确保并发下载同一文件时的安全性
    _download_locks = {}
    _lock = threading.Lock()
    
    cache_key = hashlib.md5(f"{bucket_name}/{object_name}".encode()).hexdigest()
    local_file_path = Path(local_cache_dir) / cache_key
    original_filename = Path(local_cache_dir) / bucket_name / object_name
    
    # local_file_path = os.path.join(local_cache_dir, cache_key)
    # original_filename = os.path.basename(object_name)
    
    # 双重检查锁定
    if not force_refresh and os.path.exists(local_file_path):
        return local_file_path
    
    # 获取或创建该文件的锁
    with _lock:
        if cache_key not in _download_locks:
            _download_locks[cache_key] = threading.Lock()
        file_lock = _download_locks[cache_key]
    
    with file_lock:
        # 再次检查（可能在等待锁时其他线程已下载）
        if not force_refresh and os.path.exists(local_file_path):
            return local_file_path
        
        os.makedirs(local_cache_dir, exist_ok=True)
        logger.info(f"开始下载文件{original_filename}")
        minio_client.fget_object(bucket_name, object_name, original_filename)
        extract_to = local_file_path
        with tarfile.open(original_filename, mode='r:gz') as tar:
            # 解压所有内容到指定目录
            tar.extractall(path=extract_to)
            logger.info(f"文件{original_filename}解压到{extract_to}")

        return local_file_path


def upload_raw(bucket_name: str, object_name: str, local_path) -> str:
    """上传单个文件（不压缩），返回对象名。用于 normalize 产出的 mcap。"""
    object_name = str(object_name).replace('\\', '/')
    minio_client.fput_object(bucket_name, object_name, str(local_path))
    logger.info(f"已上传 {local_path} -> {bucket_name}/{object_name}")
    return object_name


def compress(fold):
    output = str(fold) + ".tar.gz"
    try:
        with tarfile.open(output, 'w:gz') as tar:
            for root, dirs, files in os.walk(fold):
                for file in files:
                    full_path = os.path.join(root, file)
                    arcname = os.path.relpath(full_path, fold)
                    tar.add(full_path, arcname=arcname)
        #     tar.add(fold)
        return output
    except Exception as err:
        logging.info(f"压缩文件失败: {err}")

def upload_file(bucket, object_name, fold):
    file_name = Path(object_name).name

    if isinstance(object_name, Path):
        object_name = str(object_name)

    object_name = object_name.replace('\\', '/')

    sourcefile = compress(fold)

    minio_client.fput_object(
        bucket, 
        object_name, 
        sourcefile
    )
    expiry = timedelta(days=7)

    # 生成下载链接
    url = minio_client.presigned_get_object(
        bucket, 
        object_name, 
        expires=expiry
    )
    json_string = json.dumps([{
        "name": file_name,
        "url": url
    }])
    return json_string

def download_stream(bucket_name, object_name):
    response = minio_client.get_object(bucket_name, object_name)
    return response