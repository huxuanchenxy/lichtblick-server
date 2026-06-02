
from minio import Minio
from minio.error import S3Error
from pathlib import Path
import tarfile
import os
import json
from datetime import datetime, timedelta
import logging

client = Minio(
    "10.89.34.9:4002",      # 替换为你的 MinIO 地址和端口
    access_key="minioadmin",  # 替换为你的 Access Key
    secret_key="minioadmin",  # 替换为你的 Secret Key
    secure=False                    # 是否使用 HTTPS
)

download_dir = "download"

def get_cache_path(bucket_name, object_name):
    file = Path(download_dir) / bucket_name / object_name
    return file

def download_file_bytes(bucket_name, object_name):
    
    try:
        # 获取对象数据流
        response = client.get_object(bucket_name, object_name)
        
        # 读取数据，例如读取文本内容
        data = response.read()
        # print(f"文件内容: {data.decode('utf-8')}")
        
        # 别忘了关闭响应流，释放网络资源
        response.close()
        response.release_conn()
        return data
    except Exception as err:
        logging.info(f"下载文件失败: {err}")

def download_file(bucket_name, object_name):
    save_path = get_cache_path(bucket_name, object_name)
    try:
        client.fget_object(bucket_name, object_name, save_path)
        return save_path
    except Exception as err:
        logging.info(f"下载文件失败: {err}")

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

def upload_file(bucket, fold, file_name):
    # object_path = os.path.relpath(fold, Path(download_dir) / bucket)
    object_path = fold.relative_to(Path(download_dir) / bucket)
    file_name = file_name + ".tar.gz"
    # object_name = os.path.join(object_path, file_name)
    object_name = str(object_path / file_name)

    object_name = object_name.replace('\\', '/')

    sourefile = compress(fold)

    client.fput_object(
        bucket, 
        object_name, 
        sourefile
    )
    expiry = timedelta(days=7)

    # 生成下载链接
    url = client.presigned_get_object(
        bucket, 
        object_name, 
        expires=expiry
    )
    json_string = json.dumps([{
        "name": file_name,
        "url": url
    }])
    return json_string
    
    
    