import os
import logging
from flask import Flask
from flask_cors import CORS

from app.db import db
from app.commands import init_command
from app.views import bp_annotation
from app.views import bp_other

def create_app(initdb=False):
    app = Flask(__name__, instance_relative_config=True)
    # app.config.from_pyfile('application.cfg')
    app.config.setdefault('LOGLEVEL', 'INFO')  # 如果不存在则设置默认值
    logging.basicConfig(format='%(asctime)s - %(levelname)s: %(message)s',
                        level=app.config["LOGLEVEL"])

    app.config["SQLALCHEMY_DATABASE_URI"] = "mysql+pymysql://root:root@10.89.34.9:4001/lowcode_copy"
    CORS(app)
    
    # CORS 配置
#     CORS(app, 
#          origins=['http://localhost:8080'],
#          methods=['GET', 'POST', 'PUT', 'DELETE', 'OPTIONS'],
#          allow_headers=['Content-Type', 'Authorization', 'api-version'],
#          supports_credentials=True)
     
    
    # 初始化数据库
    db.init_app(app)
    
    # 初始化命令
    init_command(app)

    
    
    app.register_blueprint(bp_annotation)
    app.register_blueprint(bp_other)

    return app
