import os
import sys
import json
import uuid
import struct
import base64
import getpass
from datetime import datetime, timedelta
from minio import Minio
from minio.error import S3Error
import pymysql
import io
import requests
from Crypto.PublicKey import RSA
from Crypto.Cipher import PKCS1_v1_5
import logging

# 允许的文件后缀
ALLOWED_EXTENSIONS = ['.mcap', '.bag']
# 后缀 -> t_datalist.c_wenjianleixing 类型码（mcap=1、hdf5=2、bag=3、lerobot=4、图片=5）
FILE_TYPE_CODES = {'.mcap': 1, '.bag': 3}
CONFIG_FILE = 'upload_config.json'

# ==================== 判断字符串是否包含中文字符 ====================
def contains_chinese(text):
    """检查字符串中是否包含中文字符"""
    for char in text:
        if '一' <= char <= '鿿':
            return True
    return False

# ==================== MCAP 文件时长解析【彻底修复total_seconds报错】 ====================
def get_mcap_duration(file_path):
    try:
        from mcap.reader import make_reader
        start_ts = None
        end_ts = None
        with open(file_path, 'rb') as f:
            reader = make_reader(f)
            for _, _, message in reader.iter_messages():
                # log_time 本身就是纳秒整数，直接转秒，不使用timedelta
                ts_ns = message.log_time
                if ts_ns <= 0:
                    continue
                ts_sec = ts_ns / 1_000_000_000
                if start_ts is None or ts_sec < start_ts:
                    start_ts = ts_sec
                if end_ts is None or ts_sec > end_ts:
                    end_ts = ts_sec
        if start_ts is not None and end_ts is not None:
            return round(end_ts - start_ts, 3)
        return 0.0
    except Exception as e:
        print(f"解析MCAP失败: {e}")
        return 0.0

# ==================== BAG 文件时长解析（纯Python，无ROS依赖） ====================
def get_bag_duration(file_path):
    try:
        with open(file_path, 'rb') as f:
            header = f.read(13)
            if not header.startswith(b'#ROSBAG'):
                return 0.0

            start_time = None
            end_time = None
            chunk_buffer = b''
            while True:
                data = f.read(8192)
                if not data:
                    break
                chunk_buffer += data

                pos = 0
                while pos < len(chunk_buffer) - 12:
                    hdr_len = struct.unpack_from('<I', chunk_buffer, pos)[0]
                    if pos + hdr_len > len(chunk_buffer):
                        break
                    hdr = chunk_buffer[pos:pos+hdr_len]
                    if b'start_time' in hdr or b'end_time' in hdr:
                        try:
                            secs = struct.unpack_from('<Q', hdr, 8)[0]
                            nsecs = struct.unpack_from('<Q', hdr, 16)[0]
                            t = secs + nsecs / 1e9
                            if start_time is None or t < start_time:
                                start_time = t
                            if end_time is None or t > end_time:
                                end_time = t
                        except:
                            pass
                    pos += hdr_len
                chunk_buffer = chunk_buffer[pos:]

        if start_time and end_time:
            return round(end_time - start_time, 3)
    except Exception as e:
        print(f"解析BAG失败: {e}")
        return 0.0

# ==================== 日志记录器 ====================
def setup_logger(upload_dir, show_log=True):
    """设置日志记录器，日志文件保存到上传目录中，文件名包含精确到秒的时间戳"""
    log_filename = datetime.now().strftime("upload_%Y%m%d_%H%M%S.log")
    log_path = os.path.join(upload_dir, log_filename)

    # 配置日志记录器
    handlers = [
        logging.FileHandler(log_path, encoding='utf-8')
    ]

    # 根据配置决定是否添加控制台处理器
    if show_log:
        handlers.append(logging.StreamHandler(sys.stdout))

    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s',
        handlers=handlers
    )

    return logging.getLogger("FileUploadLogger")

# ==================== 初始化日志器（PyInstaller兼容） ====================
def init_logger(show_log=True):
    """初始化日志器，处理打包后的路径问题"""
    # 使用 sys._MEIPASS 判断是否为 PyInstaller 打包环境
    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        # PyInstaller 打包后，资源文件在临时目录中
        base_dir = sys._MEIPASS
    else:
        # 开发环境或未打包，使用脚本所在目录
        base_dir = _exe_dir()

    # 确保目录存在
    os.makedirs(base_dir, exist_ok=True)

    # 设置日志记录器
    return setup_logger(base_dir, show_log)

# ==================== 时间格式化 ====================
def format_duration(seconds):
    # 强制转浮点，防止int类型异常
    try:
        sec = float(seconds)
    except:
        return "0秒"
    if sec <= 0:
        return "0秒"
    hours = int(sec // 3600)
    minutes = int((sec % 3600) // 60)
    remain = sec % 60
    secs = int(remain)
    ms = int((remain - secs) * 1000)
    parts = []
    if hours > 0:
        parts.append(f"{hours}小时")
    if minutes > 0:
        parts.append(f"{minutes}分钟")
    if ms > 0:
        parts.append(f"{secs}.{ms:03d}秒")
    else:
        parts.append(f"{secs}秒")
    return " ".join(parts)

# ==================== 跨平台路径自适应 ===（支持 PyInstaller 打包后运行）===
def _exe_dir():
    """获取可执行文件所在目录（打包后）或脚本所在目录（开发时）"""
    if getattr(sys, 'frozen', False):
        # PyInstaller 打包后，sys.executable 是 exe 路径
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))

# ==================== 读取配置 ===（从 exe 同目录读取，方便用户修改）===
def read_config():
    cfg_path = os.path.join(_exe_dir(), CONFIG_FILE)
    try:
        with open(cfg_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        print(f"配置文件不存在: {cfg_path}")
        print(f"请将 upload_config.json 放到程序所在目录")
        return None
    except Exception as e:
        print(f"配置文件读取失败: {e}")
        return None

# ==================== 带自定义进度条流式上传 ====================
def upload_with_progress(minio_client, bucket, obj_name, local_path, total_size):
    bar_length = 40
    uploaded = 0
    last_percent = -1

    class ProgressStream(io.RawIOBase):
        def __init__(self, file_handle):
            self.fh = file_handle
        def read(self, size=-1):
            nonlocal uploaded, last_percent
            chunk = self.fh.read(size)
            if not chunk:
                return b""
            uploaded += len(chunk)
            percent = int((uploaded / total_size) * 100)
            if percent != last_percent:
                last_percent = percent
                filled = int(bar_length * percent / 100)
                bar = "█" * filled + "░" * (bar_length - filled)
                up_mb = uploaded / 1024 / 1024
                total_mb = total_size / 1024 / 1024
                sys.stdout.write(f"\r上传进度: [{bar}] {percent:3d}% ({up_mb:.2f}/{total_mb:.2f} MB)")
                sys.stdout.flush()
            return chunk
        def close(self):
            self.fh.close()

    try:
        with open(local_path, "rb") as fh:
            stream = ProgressStream(fh)
            minio_client.put_object(bucket, obj_name, stream, total_size)

        total_mb = total_size / 1024 / 1024
        full_bar = "█" * bar_length
        sys.stdout.write(f"\r上传进度: [{full_bar}] 100% ({total_mb:.2f}/{total_mb:.2f} MB)\n")
        sys.stdout.flush()
        return True
    except Exception as e:
        sys.stdout.write("\n")
        sys.stdout.flush()
        error_msg = f"上传进度条异常: {str(e)}"
        print(error_msg)
        raise e

# ==================== 上传单个文件主逻辑 ====================
def upload_file(file_path, minio_client, bucket, prefix, overwrite, userid, depid, db_conn, logger):
    logger.info(f"开始处理文件: {file_path}")

    try:
        ext = os.path.splitext(file_path)[1].lower()
        if ext not in ALLOWED_EXTENSIONS:
            logger.warning(f"跳过不支持格式文件: {os.path.basename(file_path)}")
            print(f"【警告】跳过不支持格式文件: {os.path.basename(file_path)}")
            return "skip"

        filename = os.path.basename(file_path)
        ext = os.path.splitext(filename)[1].lower()

        # 根据文件名是否含中文，决定 MinIO 中存储的对象名
        if contains_chinese(filename):
            storage_name = f"{uuid.uuid4().hex}{ext}"
            logger.info(f"文件名包含中文，使用随机存储名: {storage_name}")
        else:
            storage_name = filename

        object_name = f"{prefix}/{storage_name}".replace("\\", "/")
        full_path = f"{bucket}/{object_name}"
        file_size = os.path.getsize(file_path)
        size_mb = round(file_size / 1024 / 1024, 2)
        logger.info(f"文件大小: {size_mb} MB")

        # 兼容两种文件不存在错误码
        minio_exist = False
        try:
            minio_client.stat_object(bucket, object_name)
            minio_exist = True
            # logger.info(f"MinIO中文件已存在: {full_path}")
        except S3Error as err:
            if err.code in ("NotFound", "NoSuchKey"):
                minio_exist = False
                logger.info(f"MinIO中文件不存在: {full_path}")
            else:
                logger.error(f"检查MinIO文件存在性失败: {err}")
                raise err

        # 检查数据库记录
        db_exist = False
        db_data = None
        try:
            cursor = db_conn.cursor()
            cursor.execute(
                "SELECT datalistId,c_wenjianquanlujing FROM t_datalist WHERE c_wenjianmingcheng=%s AND ownerDepartment=%s AND isDeleted=0 LIMIT 1",
                (filename, depid)
            )
            db_data = cursor.fetchone()
            if db_data is not None:
                db_exist = True
                object_name = db_data[1]
                logger.info(f"数据库记录已存在: {filename}, object_name: {object_name}")
        except Exception as e:
            logger.error(f"检查数据库记录失败: {e}")
            return "fail"

        # 检查是否存在相同文件    or
        # if  minio_exist :
        #     logger.warning(f"文件已存在于MinIO桶中，相同前缀下已存在同名文件: {full_path}")
        #     print(f"【警告】文件已存在: {filename} ,跳过上传")
        #     return "skip"

        if db_exist:
            logger.warning(f"文件已存在于数据库中: {filename}")
            # print(f"【警告】文件已存在于数据库中: {filename}, 跳过上传")
            print(f"【警告】文件已存在: {filename} ,跳过上传")
            return "skip"

        # if (minio_exist or db_exist) and not overwrite:
        #     logger.info(f"文件已存在且不允许覆盖，跳过: {filename}")
        #     print(f"文件已存在，跳过: {filename}")
        #     return "skip"

        print(f"\n开始上传: {filename} (总大小 {size_mb} MB)")

        # 上传文件
        try:
            upload_with_progress(minio_client, bucket, object_name, file_path, file_size)
            print(f"文件上传成功: {filename}")
            logger.info(f"文件上传成功: {filename}")
        except Exception as e:
            logger.error(f"文件上传失败: {filename}, 错误: {str(e)}")
            print(f"上传失败: {str(e)}")
            return "fail"

        # 解析文件时长
        try:
            duration = get_mcap_duration(file_path) if ext == ".mcap" else get_bag_duration(file_path)
            dur_str = format_duration(duration)
            logger.info(f"文件解析时长成功: {filename}, 时长: {dur_str}")
        except Exception as e:
            logger.warning(f"解析文件时长失败: {filename}, 错误: {e}, 使用默认时长0")
            duration = 0.0
            dur_str = "0秒"

        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # 数据库操作
        operation =  "insert"
        try:
            cursor = db_conn.cursor()    
            if overwrite and (db_exist):
                sql = """
                UPDATE t_datalist
                SET modifiedOn=%s, modifiedBy=%s, c_wenjiandaxiao=%s, c_shujushichang=%s, c_wenjianshichang=%s,
                    c_wenjianleixing=%s
                WHERE c_wenjianmingcheng=%s AND ownerDepartment=%s AND isDeleted=0
                """
                logger.info(f"更新数据库记录: {filename}")
                # print(f"开始更新数据库: {filename}")
                operation = "update"
                cursor.execute(sql, (now, userid, size_mb, duration, dur_str,
                                     FILE_TYPE_CODES.get(ext), filename, depid))
            else:
                try:
                    pre_url = minio_client.presigned_get_object(bucket, object_name, expires=timedelta(hours=1))
                except Exception as e:
                    logger.error(f"生成预签名URL失败: {e}")
                    return "fail"

                uid = uuid.uuid4().hex
                datalist_id = f"0001003-{uid}"
                loc_data = json.dumps([{"name": filename, "url": pre_url}], ensure_ascii=False)
                # 文件类型码：本工具只处理 .mcap/.bag，后缀即可判定（mcap=1、bag=3）
                wenjianleixing = FILE_TYPE_CODES.get(ext)
                sql = """
                INSERT INTO t_datalist (
                    datalistId, createdOn, createdBy, ownerUser, ownerDepartment, modifiedOn, modifiedBy,
                    c_fileLocationMinio, c_wenjianmingcheng, c_dangqianzhuangtai, c_wenjianquanlujing,
                    c_wenjianleixing,
                    c_wenjiandaxiao, c_shujushichang, c_wenjianshichang,
                    c_qingxizhuangtai, isDeleted) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1,0)
                """
                logger.info(f"插入数据库记录: {filename}")
                # print(f"数据开始插入数据库: {filename}")
                cursor.execute(sql, (
                    datalist_id,
                    now,
                    userid,
                    userid,
                    depid,
                    now,
                    userid,
                    loc_data,
                    filename,
                    1,
                    full_path,
                    wenjianleixing,
                    size_mb,
                    duration,
                    dur_str
                ))

            db_conn.commit()
            logger.info(f"数据存储成功: {filename}")
            print(f"数据库操作:{operation}数据  {filename}，成功")
            return "ok"

        except Exception as e:
            db_conn.rollback()
            logger.error(f"数据操作失败，已回滚: {filename}, 错误: {str(e)}")
            print(f"数据操作失败，回滚: {str(e)}")

            # 删除已上传的MinIO文件
            try:
                minio_client.remove_object(bucket, object_name)
                logger.info(f"已删除MinIO中的文件: {filename}")
            except Exception as delete_err:
                logger.error(f"删除MinIO文件失败: {delete_err}")

            return "fail"

    except Exception as e:
        logger.error(f"处理文件时发生未捕获的异常: {file_path}, 错误: {str(e)}", exc_info=True)
        return "fail"

# ==================== RSA 加密密码 ====================
def get_encrypted_password(api_base, username, password):
    try:
        url = f"{api_base.rstrip('/')}/user/getPublicKey"
        res = requests.get(url, timeout=10).json()
        if res.get("code") != 200:
            error_msg = f"获取公钥失败: {res}"
            print(error_msg)
            sys.exit(1)

        public_key_pem = res["data"]["publicKey"]
        login_token = res["data"]["loginToken"]

        # JSEncrypt 接受裸 base64，pycryptodome 需要标准 PEM 格式
        if not public_key_pem.strip().startswith("-----BEGIN"):
            raw = public_key_pem.strip().replace("\n", "").replace("\r", "")
            public_key_pem = "-----BEGIN PUBLIC KEY-----\n"
            for i in range(0, len(raw), 64):
                public_key_pem += raw[i:i+64] + "\n"
            public_key_pem += "-----END PUBLIC KEY-----"

        # RSA PKCS#1 v1.5 加密（与 JSEncrypt 一致）
        rsa_key = RSA.import_key(public_key_pem)
        cipher = PKCS1_v1_5.new(rsa_key)
        payload = json.dumps({"password": password, "loginToken": login_token}, separators=(',', ':'))
        encrypted = base64.b64encode(cipher.encrypt(payload.encode("utf-8"))).decode("utf-8")
        return encrypted, login_token
    except Exception as e:
        error_msg = f"加密密码时发生异常: {str(e)}"
        print(error_msg)
        sys.exit(1)

# ==================== 用户登录 ====================
def login(api_base, username, encrypted_pwd):
    try:
        url = f"{api_base.rstrip('/')}/user/login"
        params = {
            "imgcode": None,
            "password": encrypted_pwd,
            "user": username
        }
        res = requests.post(url, json=params, timeout=10).json()
        if res.get("code") != 200:
            error_msg = f"登录失败: 用户名或者密码不正确，请联系管理员。错误信息: {res}"
            raise Exception(error_msg)
        print(f"用户：{username},登录成功。")
        return res.get("data")
    except Exception as e:
        error_msg = f"登录时发生网络异常: {str(e)}"
        raise Exception(error_msg)

# ==================== 解析上传路径（支持绝对/相对路径，跨平台） ====================
def resolve_upload_path(raw_input, exe_dir):
    """
    解析用户输入的路径：
    - 空值：返回 None（使用配置文件默认值）
    - 绝对路径：直接使用
    - 相对路径：以 exe 所在目录为基准拼接
    - 去除首尾空白和引号
    """
    if not raw_input:
        return None
    # 去除首尾空白和引号（用户可能从文件管理器拖拽路径，带引号）
    path = raw_input.strip().strip('"').strip("'")
    if not path:
        return None
    # Windows 下将反斜杠统一处理（os.path 会自动兼容，但用户可能输入混合斜杠）
    # os.path.isabs 在 Windows 下可识别 C:\\... 和 /... 两种形式
    if os.path.isabs(path):
        return os.path.normpath(path)
    # 相对路径以 exe 所在目录为基准
    return os.path.normpath(os.path.join(exe_dir, path))

# ==================== 程序入口 ====================
def main():
    try:
        # 读取配置
        config = read_config()
        if not config:
            print("配置文件读取失败，请联系管理员")
            sys.exit(1)

        # 检查是否启用命令行日志显示
        show_log = config.get("isShowLog", True)  # 默认为True，保持向后兼容

        # 初始化日志记录器
        logger = init_logger(show_log)  # 使用新的init_logger函数，支持PyInstaller
        logger.info(f"日志显示配置: {'开启' if show_log else '关闭'}")
        logger.info("程序启动，开始执行上传任务")

        # ---- 第一步：用户登录（带重试机制）----
        logger.info("开始用户登录流程")
        max_retries = config.get("max_retries ", 3)
        retry_count = 0

        while retry_count < max_retries:
            try:
                username = input("请输入用户名(回车键结束): ")
                password = getpass.getpass("请输入密码(回车键结束): ")

                # 验证输入不为空
                if not username or not password:
                    logger.error("用户名或密码为空")
                    print("用户名和密码不能为空")
                    retry_count += 1
                    if retry_count < max_retries:
                        print(f"请重新输入（剩余尝试次数：{max_retries - retry_count}）")
                        continue
                    else:
                        print("尝试次数过多，程序退出")
                        sys.exit(1)

                api_base = config["api_base"]
                encrypted_pwd = get_encrypted_password(api_base, username, password)[0]

                userdata = login(api_base, username, encrypted_pwd)
                depid = userdata["departmentId"]
                userid = userdata["userId"]
                logger.info(f"用户登录成功: {username}, 部门ID: {depid}")
                break  # 登录成功，退出循环

            except Exception as e:
                retry_count += 1
                logger.error(f"用户登录失败 (尝试 {retry_count}/{max_retries}): {str(e)}")
                print(f"登录失败: {username}")
                if retry_count < max_retries:
                    print(f"请重新输入用户名密码（剩余尝试次数：{max_retries - retry_count}）")
                else:
                    print("尝试次数过多，程序退出")
                    sys.exit(1)

        # ---- 第二步：登录成功后，提示输入上传路径 ----
        default_path = config.get("upload_path", "")
        if default_path:
            # 展示默认路径时，也做相对/绝对的友好显示
            display_default = default_path if os.path.isabs(default_path) else os.path.join(_exe_dir(), default_path)
            display_default = os.path.normpath(display_default)
            prompt_msg = f"请输入上传路径(直接按回车键则使用默认设置的路径: {display_default}): "
        else:
            prompt_msg = "请输入上传路径(回车键结束): "

        user_input = input(prompt_msg).strip()
        exe_dir = _exe_dir()

        # 用户输入为空时，使用配置文件中的 upload_path
        if not user_input:
            if default_path:
                src_dir = resolve_upload_path(default_path, exe_dir)
                logger.info(f"使用默认上传路径: {src_dir}")
            else:
                logger.error("未指定上传目录")
                print("未指定上传目录，退出")
                sys.exit(1)
        else:
            src_dir = resolve_upload_path(user_input, exe_dir)

        if not src_dir or not os.path.isdir(src_dir):
            logger.error(f"上传目录不存在: {src_dir}")
            print(f"上传目录不存在: {src_dir}，请检查路径是否正确")
            sys.exit(1)

        print(f"\n上传文件目录: {src_dir}")
        # depid 同时作为桶名和对象前缀，默认允许覆盖已有文件
        prefix = depid
        overwrite = True

        # 初始化MinIO客户端
        try:
            minio_client = Minio(
                config["minio_endpoint"],
                config["minio_access_key"],
                config["minio_secret_key"],
                secure=False
            )

            # 检查/创建桶
            # if not minio_client.bucket_exists(depid):
            #     minio_client.make_bucket(depid)
            #     logger.info(f"自动创建桶: {depid}")
            # else:
            #     logger.info(f"桶已存在: {depid}")
        except Exception as e:
            logger.error(f"初始化MinIO客户端失败: {str(e)}")
            print(f"初始化MinIO客户端失败: {str(e)}")
            sys.exit(1)

        # 初始化数据库连接
        try:
            db_conn = pymysql.connect(
                host=config["db_host"],
                port=config["db_port"],
                user=config["db_user"],
                password=config["db_password"],
                database=config["db_name"],
                charset="utf8mb4"
            )
            logger.info("数据库连接成功")
        except Exception as e:
            logger.error(f"数据库连接失败: {str(e)}")
            print(f"数据库连接失败: {str(e)}")
            sys.exit(1)

        # 扫描目录
        try:
            print(f"目录扫描中……")
            file_list = []
            for root, _, files in os.walk(src_dir):
                for f in files:
                    file_path = os.path.join(root, f)
                    file_list.append(file_path)
            logger.info(f"共扫描到 {len(file_list)} 个文件")
            print(f"共扫描到 {len(file_list)} 个文件\n")
        except Exception as e:
            logger.error(f"目录扫描失败: {str(e)}")
            print(f"目录扫描失败: {str(e)}")
            db_conn.close()
            sys.exit(1)

        # 统计结果
        success = 0
        skip_cnt = 0
        fail_cnt = 0

        # 处理每个文件
        logger.info("开始批量上传文件")
        for i, fp in enumerate(file_list, 1):
            logger.info(f"处理进度: {i}/{len(file_list)} - {fp}")
            try:
                res = upload_file(fp, minio_client, "uav", prefix, overwrite, userid, depid, db_conn, logger)
                if res == "ok":
                    success += 1
                    logger.info(f"上传成功: {fp}")
                elif res == "skip":
                    skip_cnt += 1
                    logger.info(f"跳过文件: {fp}")
                else:
                    fail_cnt += 1
                    logger.error(f"上传失败: {fp}")
            except Exception as e:
                fail_cnt += 1
                logger.error(f"处理文件时发生异常: {fp}, 错误: {str(e)}", exc_info=True)

        # 关闭数据库连接
        try:
            db_conn.close()
            logger.info("数据库连接已关闭")
        except Exception as e:
            logger.error(f"关闭数据库连接时出错: {str(e)}")

        # 输出汇总信息
        print("\n==================== 上传汇总 ====================")
        logger.info(f"上传完成 - 成功: {success}, 跳过: {skip_cnt}, 失败: {fail_cnt}")
        print(f"成功上传: {success} 个")
        print(f"跳过文件: {skip_cnt} 个")
        print(f"上传失败: {fail_cnt} 个")

        logger.info("程序执行完成")
    except Exception as e:
        logger.error(f"程序执行过程中发生未捕获的异常: {str(e)}", exc_info=True)
        print(f"\n程序异常: {e}")
        sys.exit(1)

if __name__ == "__main__":
    try:
        print("==================== 具身智能数据管理平台-文件上传工具 ====================")
        main()
    except KeyboardInterrupt:
        print("\n用户中断操作")
    except Exception as e:
        print(f"\n程序异常: {e}")
    finally:
        # Windows 下打包的 exe 执行完毕后暂停，等待用户按任意键再关闭控制台
        if sys.platform == "win32":
            try:
                import msvcrt
            except ImportError:
                pass
            else:
                print("\n按任意键退出...")
                msvcrt.getch()