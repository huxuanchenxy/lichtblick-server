from flask_minio import Minio
from flask_sqlalchemy import SQLAlchemy
from app.models.base import Base


db = SQLAlchemy(model_class=Base)

# 创建全局实例但未初始化
minio_client = Minio()

def init_minio(app):
    """初始化 MinIO 客户端"""
    minio_client.init_app(app)
    return minio_client