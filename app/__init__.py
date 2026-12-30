import os
import logging
from flask import Flask, send_from_directory, send_file
from flask_cors import CORS
from pathlib import Path
import configparser
from app.extensions import db
from app.views import bp_annotation
from app.views import bp_annotation_version
from app.views import bp_other
from app.views import bp_monitor
from app.views import bp_convert
from app.views import bp_pcanno
from app.views import register_pcanno_static
from app.views import bp_lowcode
from app.schedule.job_scheduler import start_schedule
from app.utils.caijiyuan1_sync import start_sync_listener
from app.services.jobs import JobRegistry
from app.views import bp_dict
from app.views import bp_robot
from app.views import bp_taskaction
from app.views import bp_collectdemand
from app.views import bp_project

def setup_logging():
    """配置日志：同时输出到文件和终端"""
    log_dir = "logs"
    if not os.path.exists(log_dir):
        os.makedirs(log_dir)
    file_path = f"{log_dir}/app.log"
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler(file_path, encoding='utf-8'),
            logging.StreamHandler()
        ]
    )

def create_app(initdb=False):
    app = Flask(__name__, instance_relative_config=True)
    # 保留接口返回字段的插入顺序（如机器人导出 JSON 希望按表单字段顺序展示，
    # 而不是被默认按 Unicode 排序）。前端均按 key 取值，不受影响。
    app.json.sort_keys = False

    config = configparser.ConfigParser()
    # 读取 INI 文件
    config.read('config.ini', encoding='utf-8')
    setup_logging()
    # 数据库配置
    host_db = config.get('DATABASE', 'host')
    port_db = config.getint('DATABASE', 'port')
    # app.config["SQLALCHEMY_DATABASE_URI"] = "mysql+pymysql://root:root@10.89.34.9:4001/lowcode_copy"
    app.config["SQLALCHEMY_DATABASE_URI"] = f"mysql+pymysql://root:root@{host_db}:{port_db}/lowcode_copy"

    # minio配置
    host_minio = config.get('MINIO', 'host')
    port_minio = config.getint('MINIO', 'port')
    app.config['MINIO_URL'] = f'{host_minio}:{port_minio}'  # 服务端地址
    app.config['MINIO_ACCESS_KEY'] = 'minioadmin' # 你的 Access Key
    app.config['MINIO_SECRET_KEY'] = 'minioadmin' # 你的 Secret Key
    app.config['MINIO_SECURE_CONNECTION'] = False # 是否使用HTTPS

    # 大文件上传专用配置：独立读 [UPLOAD_MINIO]，与上面的 [MINIO] 完全隔离。
    # 端点/AK/SK 决定文件传到哪台 MinIO；缺段时回退到 [MINIO]，保证老环境仍能启动。
    up_sec = 'UPLOAD_MINIO'
    if config.has_section(up_sec):
        app.config['UPLOAD_MINIO_ENDPOINT'] = config.get(
            up_sec, 'endpoint',
            fallback=f'http://{host_minio}:{port_minio}')
        app.config['UPLOAD_MINIO_ACCESS_KEY'] = config.get(
            up_sec, 'access_key', fallback=app.config['MINIO_ACCESS_KEY'])
        app.config['UPLOAD_MINIO_SECRET_KEY'] = config.get(
            up_sec, 'secret_key', fallback=app.config['MINIO_SECRET_KEY'])
        app.config['UPLOAD_MINIO_BUCKET'] = config.get(
            up_sec, 'bucket', fallback='drivdernet_abc')
        app.config['UPLOAD_MINIO_SECURE'] = config.getboolean(
            up_sec, 'secure', fallback=False)
        app.config['UPLOAD_PRESIGN_EXPIRES'] = config.getint(
            up_sec, 'presign_expires', fallback=3600)
        app.config['UPLOAD_PROXY_PREFIX'] = config.get(
            up_sec, 'proxy_prefix', fallback='/other')
    else:
        app.config['UPLOAD_MINIO_ENDPOINT'] = app.config['MINIO_URL']
        app.config['UPLOAD_MINIO_ACCESS_KEY'] = app.config['MINIO_ACCESS_KEY']
        app.config['UPLOAD_MINIO_SECRET_KEY'] = app.config['MINIO_SECRET_KEY']
        app.config['UPLOAD_MINIO_BUCKET'] = 'drivdernet_abc'
        app.config['UPLOAD_MINIO_SECURE'] = False
        app.config['UPLOAD_PRESIGN_EXPIRES'] = 3600
        app.config['UPLOAD_PROXY_PREFIX'] = '/other'

    # 定时任务配置
    period = config.getint('TASK', 'period')
    app.config['TASK_PERIOD'] = period
    # 每种任务同时运行的上限；config.ini [TASK] 里的同名项可覆盖，
    # 没写就用 Job 类自己的 max_running（见 app/services/jobs/*.py）
    max_running = {
        "batch": 3,       # 一次导出多个数据时在一条任务里连续转换，吃内存
        "normalize": 2,
    }
    # [TASK] 下除 period 外的项都当作某类任务的并发上限；
    # 类型名以 JobRegistry 为准（info/quality 没写默认值但也合法），
    # 注册表里没有的 key 是写错了，记一条 warning 后忽略。
    if config.has_section('TASK'):
        known = set(JobRegistry.all())
        for key, _ in config.items('TASK'):
            if key == 'period':
                continue
            if key not in known:
                logging.warning(f"config.ini [TASK] 里有未知任务类型 {key!r}，已忽略"
                                f"（可用：{', '.join(sorted(known))}）")
                continue
            max_running[key] = config.getint('TASK', key)
    app.config['JOB_MAX_RUNNING'] = max_running
    
    # CORS(app)
    # ETag 必须显式暴露：Uppy 分片上传后要读它做 CompleteMultipartUpload，
    # 浏览器默认视其为 unsafe header，不暴露则报 "Missing ETag in uploadPart response headers"。
    # supports_credentials=True：浏览器 sendBeacon（取消/关页面兜底清理临时分片）的凭据模式
    # 固定为 include，预检响应必须带 Access-Control-Allow-Credentials: true 才放行。
    CORS(app, supports_credentials=True, expose_headers=['Accept-Ranges', 'Content-Range', 'Content-Length', 'ETag'])
    
    # CORS 配置
#     CORS(app, 
#          origins=['http://localhost:8080'],
#          methods=['GET', 'POST', 'PUT', 'DELETE', 'OPTIONS'],
#          allow_headers=['Content-Type', 'Authorization', 'api-version'],
#          supports_credentials=True)
    BASE_DIR = Path(__file__).resolve().parent.parent  # 项目根目录
    
    @app.route('/files/<path:filename>')
    def static_file(filename):
        response = send_from_directory(BASE_DIR / "./files", filename, conditional=True)
        # response.headers['Accept-Ranges'] = 'bytes'
        if 'Access-Control-Expose-Headers' not in response.headers:
            response.headers['Access-Control-Expose-Headers'] = 'Accept-Ranges, Content-Range, Content-Length'
        else:
            current = response.headers['Access-Control-Expose-Headers']
            if 'Accept-Ranges' not in current:
                response.headers['Access-Control-Expose-Headers'] = f"{current}, Accept-Ranges"
        return response
        # return send_file(filename)
    
    # 初始化数据库
    db.init_app(app)
    
    # 初始化minio
    from app.extensions import init_minio
    init_minio(app)

    # 注册后台处理 Job（统一任务表 t_shujujob）
    from app.services import jobs as _jobs  # noqa: F401  触发 JobRegistry.register

    # 启动定时任务
    start_schedule(app)
    # 采集人员从表 -> 主表「采集员1」保存事件驱动同步（走明道云保存接口，刷新页面缓存）
    start_sync_listener(app)

    app.register_blueprint(bp_annotation)

    # 标注版本（按数据 + 版本号整份 JSON 存取，乐观锁）
    app.register_blueprint(bp_annotation_version)
    app.register_blueprint(bp_other)
    app.register_blueprint(bp_monitor)
    app.register_blueprint(bp_convert)

    # 点云标注工具（从 pointcloud 项目移植）：/api/* + 静态数据/前端
    app.register_blueprint(bp_pcanno)
    register_pcanno_static(app)

    # 低代码平台登录用户代理接口（/pointcloud/login-user）
    app.register_blueprint(bp_lowcode)

    # 数据字典 CRUD（/dict）
    app.register_blueprint(bp_dict)

    # 机器人管理 + 数据流从表 CRUD（/robot）
    app.register_blueprint(bp_robot)

    # 任务动作 CRUD（/taskaction）
    app.register_blueprint(bp_taskaction)

    # 采集需求 CRUD（/collectdemand）
    app.register_blueprint(bp_collectdemand)

    # 项目列表及成员/采集需求从表 CRUD（/project）
    app.register_blueprint(bp_project)

    return app
