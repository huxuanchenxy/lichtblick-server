"""机器人管理 CRUD 接口（url_prefix=/robot）。

主表 t_jiqirenguanli：list/add/update/delete
从表 t_jiqirenstream：streams/stream-add/stream-update/stream-delete（一对多）
响应统一 {code, data, message}，code=0 成功；删除为逻辑删除。
"""

import os
import uuid
from pathlib import Path

from flask import Blueprint, request

from app.models import JiqirenGuanli, JiqirenStream
from app.repos import RobotRepo
from app.utils.utils import parse_params

bp = Blueprint('robot', __name__, url_prefix='/robot')
repo = RobotRepo()

# 机器人图片存储目录：项目根/files/uploads/robot/，与 /files/<path> 静态路由同源。
# 数据库只保存相对路径（如 uploads/robot/xxxx.png），前端用 /files/ + 相对路径访问。
BASE_DIR = Path(__file__).resolve().parent.parent.parent
IMAGE_DIR = BASE_DIR / 'files' / 'uploads' / 'robot'
IMAGE_URL_PREFIX = '/files/'          # 静态路由前缀
IMAGE_REL_PREFIX = 'uploads/robot/'   # 存入数据库的相对路径前缀
ALLOWED_IMAGE_EXT = {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp'}
MAX_IMAGE_BYTES = 10 * 1024 * 1024     # 单图上限 10MB


def _int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def guanli_to_dict(item):
    if item is None:
        return None
    return {
        "id": item.id,
        "jiqirenguanliId": item.jiqirenguanliId,
        "name": item.name,
        "modelId": item.model_id,
        "sampleFreq": item.sample_freq,
        "imageWidth": item.image_width,
        "imageHeight": item.image_height,
        "image": item.image,
    }


def stream_to_dict(item):
    if item is None:
        return None
    return {
        "id": item.id,
        "jiqirenStreamId": item.jiqirenStreamId,
        "guanliId": item.guanli_id,
        "name": item.name,
        "feature": item.feature,
        "decodeType": item.decode_type,
        "decodeValue": item.decode_value,
    }


# ---------------- 主表 ----------------

@bp.route('/list', methods=['GET', 'POST'])
def list_items():
    try:
        data = [guanli_to_dict(i) for i in repo.get_all()]
        return {"code": 0, "data": data, "message": ""}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}


@bp.route('/check-name', methods=['POST'])
@parse_params
def check_name():
    """名称查重（供前端表单 blur 时实时校验）。
    scope=robot：机器人名称主表全局唯一；scope=stream：topic 名称同一机器人下唯一。
    id 为编辑时排除自身；guanliId 为 topic 查重所需的机器人业务 id。
    """
    try:
        scope = (request.params.get('scope', '') or '').strip()
        name = (request.params.get('name', '') or '').strip()
        exclude_id = request.params.get('id', '')
        if not name:
            return {"code": 0, "data": {"exists": False}, "message": ""}
        if scope == 'stream':
            guanli_id = (request.params.get('guanliId', '') or '').strip()
            exists = bool(guanli_id) and repo.stream_name_exists(guanli_id, name, exclude_id=exclude_id)
        else:
            exists = repo.name_exists(name, exclude_id=exclude_id)
        return {"code": 0, "data": {"exists": exists}, "message": ""}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}


@bp.route('/add', methods=['POST'])
@parse_params
def add_item():
    try:
        name = (request.params.get('name', '') or '').strip()
        if not name:
            return {"code": 1, "data": None, "message": "机器人名称不能为空"}
        if repo.name_exists(name):
            return {"code": 1, "data": None, "message": "机器人名称已存在，请勿重名"}
        user_id = (request.params.get('userId', '') or '').strip()
        dep_id = (request.params.get('departmentId', '') or '').strip()
        data = JiqirenGuanli(
            name=name,
            model_id=_int(request.params.get('modelId')),
            sample_freq=_int(request.params.get('sampleFreq')),
            image_width=_int(request.params.get('imageWidth')),
            image_height=_int(request.params.get('imageHeight')),
            image=(request.params.get('image', '') or '').strip() or None,
            is_deleted=0,
        )
        repo.insert(data, user_id=user_id, dep_id=dep_id)
        return {"code": 0, "data": guanli_to_dict(data), "message": ""}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}


@bp.route('/update', methods=['POST'])
@parse_params
def update_item():
    try:
        item_id = request.params.get('id', '')
        name = (request.params.get('name', '') or '').strip()
        if not item_id:
            return {"code": 1, "data": None, "message": "缺少 id"}
        if not name:
            return {"code": 1, "data": None, "message": "机器人名称不能为空"}
        if repo.name_exists(name, exclude_id=item_id):
            return {"code": 1, "data": None, "message": "机器人名称已存在，请勿重名"}
        user_id = (request.params.get('userId', '') or '').strip()
        data = {
            "name": name,
            "model_id": _int(request.params.get('modelId')),
            "sample_freq": _int(request.params.get('sampleFreq')),
            "image_width": _int(request.params.get('imageWidth')),
            "image_height": _int(request.params.get('imageHeight')),
            "image": (request.params.get('image', '') or '').strip() or None,
        }
        result = repo.update(item_id, data, user_id=user_id)
        return {"code": 0, "data": result, "message": ""}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}


@bp.route('/delete', methods=['POST'])
@parse_params
def delete_item():
    try:
        item_id = request.params.get('id', '')
        if not item_id:
            return {"code": 1, "data": None, "message": "缺少 id"}
        result = repo.delete(item_id)
        return {"code": 0, "data": result, "message": ""}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}


# ---------------- 从表 ----------------

@bp.route('/streams', methods=['GET', 'POST'])
@parse_params
def list_streams():
    try:
        guanli_id = (request.params.get('guanliId', '') or '').strip()
        if not guanli_id:
            return {"code": 1, "data": None, "message": "缺少 guanliId"}
        data = [stream_to_dict(i) for i in repo.get_streams(guanli_id)]
        return {"code": 0, "data": data, "message": ""}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}


@bp.route('/stream-add', methods=['POST'])
@parse_params
def add_stream():
    try:
        guanli_id = (request.params.get('guanliId', '') or '').strip()
        name = (request.params.get('name', '') or '').strip()
        if not guanli_id:
            return {"code": 1, "data": None, "message": "缺少 guanliId"}
        if not name:
            return {"code": 1, "data": None, "message": "topic名称不能为空"}
        if repo.stream_name_exists(guanli_id, name):
            return {"code": 1, "data": None, "message": "该机器人下 topic名称已存在，请勿重名"}
        user_id = (request.params.get('userId', '') or '').strip()
        data = JiqirenStream(
            guanli_id=guanli_id,
            name=name,
            feature=(request.params.get('feature', '') or '').strip() or None,
            decode_type=_int(request.params.get('decodeType')),
            decode_value=(request.params.get('decodeValue', '') or '').strip() or None,
            is_deleted=0,
        )
        repo.insert_stream(data, user_id=user_id)
        return {"code": 0, "data": stream_to_dict(data), "message": ""}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}


@bp.route('/stream-update', methods=['POST'])
@parse_params
def update_stream():
    try:
        stream_id = request.params.get('id', '')
        name = (request.params.get('name', '') or '').strip()
        if not stream_id:
            return {"code": 1, "data": None, "message": "缺少 id"}
        if not name:
            return {"code": 1, "data": None, "message": "topic名称不能为空"}
        # 编辑时需要知道该 stream 属于哪个机器人，才能在同一机器人范围内查重
        current = repo.get_stream_by_id(stream_id)
        if not current:
            return {"code": 1, "data": None, "message": "导出规则不存在"}
        if repo.stream_name_exists(current.guanli_id, name, exclude_id=stream_id):
            return {"code": 1, "data": None, "message": "该机器人下 topic名称已存在，请勿重名"}
        user_id = (request.params.get('userId', '') or '').strip()
        data = {
            "name": name,
            "feature": (request.params.get('feature', '') or '').strip() or None,
            "decode_type": _int(request.params.get('decodeType')),
            "decode_value": (request.params.get('decodeValue', '') or '').strip() or None,
        }
        result = repo.update_stream(stream_id, data, user_id=user_id)
        return {"code": 0, "data": result, "message": ""}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}


@bp.route('/stream-delete', methods=['POST'])
@parse_params
def delete_stream():
    try:
        stream_id = request.params.get('id', '')
        if not stream_id:
            return {"code": 1, "data": None, "message": "缺少 id"}
        result = repo.delete_stream(stream_id)
        return {"code": 0, "data": result, "message": ""}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}


# ---------------- 图片上传 ----------------

@bp.route('/upload-image', methods=['POST'])
def upload_image():
    """上传机器人图片，保存到 files/uploads/robot/，返回相对路径。

    前端预览：baseUrl + '/files/' + 返回的 relativePath。
    数据库字段 c_jiqirentupian 保存 relativePath（如 uploads/robot/xxx.png）。
    不套 @parse_params，直接用 request.files 处理 multipart/form-data。
    """
    try:
        file = request.files.get('file')
        if file is None or not file.filename:
            return {"code": 1, "data": None, "message": "未选择图片文件"}

        ext = Path(file.filename).suffix.lower()
        if ext not in ALLOWED_IMAGE_EXT:
            return {"code": 1, "data": None,
                    "message": "仅支持图片格式：" + '/'.join(sorted(ALLOWED_IMAGE_EXT))}

        # 读取内容并校验大小（限制恶意超大文件）
        content = file.read()
        if len(content) > MAX_IMAGE_BYTES:
            return {"code": 1, "data": None, "message": "图片不能超过 10MB"}
        if not content:
            return {"code": 1, "data": None, "message": "图片文件为空"}

        IMAGE_DIR.mkdir(parents=True, exist_ok=True)
        filename = f"{uuid.uuid4().hex}{ext}"
        abs_path = IMAGE_DIR / filename
        with open(abs_path, 'wb') as f:
            f.write(content)

        relative_path = f"{IMAGE_REL_PREFIX}{filename}"
        url = f"{IMAGE_URL_PREFIX}{relative_path}"
        return {"code": 0, "data": {"relativePath": relative_path, "url": url}, "message": ""}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}
