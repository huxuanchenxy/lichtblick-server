import os
import hashlib
from minio import Minio
from minio.error import S3Error
import logging
from pathlib import Path
import tarfile

logger = logging.getLogger(__name__)

local_cache_dir = "./cache"
from app.extensions import minio_client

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

