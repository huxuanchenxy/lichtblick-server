from flask_minio import Minio

# 创建全局实例但未初始化
minio_client = Minio()

def init_minio(app):
    """初始化 MinIO 客户端"""
    minio_client.init_app(app)
    return minio_client