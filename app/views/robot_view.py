"""机器人管理 CRUD 接口（url_prefix=/robot）。

主表 t_jiqirenguanli：list/get/add/update/delete
从表 t_jiqirenstream：streams/stream-add/stream-update/stream-delete（一对多）
响应统一 {code, data, message}，code=0 成功；删除为逻辑删除。
"""

import os
import uuid
from pathlib import Path

from flask import Blueprint, g, request

from app.models import JiqirenGuanli, JiqirenStream
from app.repos import DictRepo, RobotRepo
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


def _format_datetime(value):
    """把 datetime 格式化为 'YYYY-MM-DD HH:MM:SS'；空值返回空串。"""
    if not value:
        return ''
    try:
        return value.strftime('%Y-%m-%d %H:%M:%S')
    except (AttributeError, TypeError):
        return str(value)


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
        "createdOn": _format_datetime(item.createdOn),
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


@bp.route('/get', methods=['GET', 'POST'])
@parse_params
def get_item():
    """按机器人业务主键 id（GUID，即 jiqirenguanliId）获取详情，含从表导出规则。

    支持 GET /robot/get?id=xx 与 POST /robot/get {"id": xx}。
    id 为明道云对象业务 ID（如 0001038-27181bb13e62442da7e862f2734479dd），
    优先按 jiqirenguanliId 查询；若为纯数字则再兼容自增 autoId。均排除逻辑删除。
    从表按主表业务 ID jiqirenguanliId 关联查询。
    返回值的 modelId / decodeType 由字典 c_paixuhao 转为字典名称，便于直接阅读。
    """
    try:
        item_id = str(request.params.get('id', '') or '').strip()
        if not item_id:
            return {"code": 1, "data": None, "message": "缺少 id"}
        item = repo.get_by_business_id(item_id)
        if item is None and item_id.isdigit():
            item = repo.get_by_id(item_id)
        if not item:
            return {"code": 1, "data": None, "message": "机器人不存在"}
        data = guanli_to_dict(item)
        data['modelId'] = _dict_id_to_name(DICT_TYPE_MODEL, data.get('modelId'))
        streams = []
        for s in repo.get_streams(item.jiqirenguanliId):
            sd = stream_to_dict(s)
            sd['decodeType'] = _dict_id_to_name(DICT_TYPE_DECODE, sd.get('decodeType'))
            streams.append(sd)
        data['streams'] = streams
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


@bp.route('/delete-batch', methods=['POST'])
@parse_params
def delete_batch_items():
    """按选中的主表 id 批量逻辑删除机器人（含从表）。"""
    try:
        ids = request.params.get('ids') or []
        if isinstance(ids, str):
            import json
            try:
                ids = json.loads(ids)
            except Exception:
                ids = [x for x in ids.split(',') if x]
        if not ids:
            return {"code": 1, "data": None, "message": "请先选择要删除的机器人"}
        result = repo.delete_batch(ids)
        return {"code": 0, "data": result, "message": f"成功删除 {result} 条"}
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


# ---------------- 复制 / 导出 / 导入 ----------------

# 导出 JSON 使用页面表单上的中文标签作为属性名，方便用户对照阅读。
# 顶层 version / robots 是数据包结构字段，页面没有对应标签，保持原样。
# 内部业务代码（增删改查/复制/校验）仍统一使用英文 key，故这里只做进出口转换。
ROBOT_EXPORT_LABELS = (
    ('name', '机器人名称'),
    ('modelId', '机器人型号'),
    ('sampleFreq', '采样频率(赫兹)'),
    ('imageWidth', '图像宽(像素)'),
    ('imageHeight', '图像高(像素)'),
    ('streams', '导出规则'),  # 数组字段放最后，前面是标量字段，更清晰
)
STREAM_EXPORT_LABELS = (
    ('name', 'topic名称'),
    ('feature', '映射为Feature'),
    ('decodeType', '解码类型'),
    ('decodeValue', '导出字段'),
)

# 这两个字段存的是数据字典 id，导出时按需求展示字典 name（中文名），导入时再还原成 id。
DICT_TYPE_MODEL = '机器人型号'
DICT_TYPE_DECODE = '解码类型'


def _dict_maps(dict_type):
    """构建某字典类型的 code(c_paixuhao)->name / name->code 映射，缓存在一次请求内。

    业务表（机器人型号 c_jiqirenxinghao、解码类型 c_jiemaleixing）存的是字典
    c_paixuhao（sort_order），不是字典 autoId。
    name->code 同时收录中文名、英文名、code，键统一 strip + 小写，便于导入宽容匹配。
    """
    cache = getattr(g, '_robot_dict_maps', None)
    if cache is None:
        cache = {}
        g._robot_dict_maps = cache
    if dict_type not in cache:
        code_to_name, name_to_code = {}, {}
        for item in DictRepo().get_all(dict_type):
            code = item.sort_order
            if code is None:
                continue
            code_to_name[str(code)] = item.label_zh
            for name in (item.label_zh, item.label_en, code):
                if name is not None and str(name).strip():
                    name_to_code[str(name).strip().lower()] = code
        cache[dict_type] = (code_to_name, name_to_code)
    return cache[dict_type]


def _dict_id_to_name(dict_type, value):
    """字典 code(c_paixuhao) -> name（中文名）；空值或查不到时原样返回。"""
    if value is None or value == '':
        return value
    code_to_name, _ = _dict_maps(dict_type)
    return code_to_name.get(str(value), value)


def _dict_name_to_id(dict_type, value):
    """字典 name -> code(c_paixuhao)；兼容中文名/英文名/数字 code，忽略大小写与空格。
    已是数字或查不到时原样返回。"""
    if value is None or value == '':
        return value
    # 旧格式存的本身就是数字 id，直接保留
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    text = str(value).strip()
    if text.lstrip('-').isdigit():
        return text
    _, name_to_id = _dict_maps(dict_type)
    return name_to_id.get(text.lower(), value)


def to_stream_display_keys(s):
    """单条导出规则：英文 key -> 页面中文标签 key；解码类型取字典 name 而非 id。"""
    out = {zh: s.get(en) for en, zh in STREAM_EXPORT_LABELS}
    out['解码类型'] = _dict_id_to_name(DICT_TYPE_DECODE, s.get('decodeType'))
    return out


def to_display_keys(d):
    """一台机器人：英文 key -> 页面中文标签 key（仅用于导出文件展示）。
    机器人型号取字典 name 而非 id。"""
    out = {}
    for en, zh in ROBOT_EXPORT_LABELS:
        if en == 'streams':
            out[zh] = [to_stream_display_keys(s) for s in (d.get('streams') or [])
                       if isinstance(s, dict)]
        elif en == 'modelId':
            out[zh] = _dict_id_to_name(DICT_TYPE_MODEL, d.get(en))
        else:
            out[zh] = d.get(en)
    return out


def from_display_keys(d):
    """导入时把中文标签 key 还原成英文内部 key；兼容原本就是英文 key 的旧格式。
    机器人型号 / 解码类型的字典 name 还原成 id，以便入库和通过字段校验。"""
    if not isinstance(d, dict):
        return d
    for en, zh in ROBOT_EXPORT_LABELS:
        if zh in d and en not in d:
            d[en] = d.pop(zh)
    if 'modelId' in d:
        d['modelId'] = _dict_name_to_id(DICT_TYPE_MODEL, d.get('modelId'))
    streams = d.get('streams')
    if isinstance(streams, list):
        for s in streams:
            if isinstance(s, dict):
                for en, zh in STREAM_EXPORT_LABELS:
                    if zh in s and en not in s:
                        s[en] = s.pop(zh)
                if 'decodeType' in s:
                    s['decodeType'] = _dict_name_to_id(DICT_TYPE_DECODE, s.get('decodeType'))
    return d


def export_item(item):
    """把一台机器人（含从表）转成可导出的纯业务数据 dict（不含 id/系统字段）。"""
    streams = repo.get_streams(item.jiqirenguanliId)
    return {
        "name": item.name,
        "modelId": item.model_id,
        "sampleFreq": item.sample_freq,
        "imageWidth": item.image_width,
        "imageHeight": item.image_height,
        "image": item.image,
        "streams": [
            {
                "name": s.name,
                "feature": s.feature,
                "decodeType": s.decode_type,
                "decodeValue": s.decode_value,
            }
            for s in streams
        ],
    }


def build_from_export(d):
    """从导出 dict 构造 (主表对象, 从表对象列表)。不含 id/业务 id/系统字段，交给 repo.insert_full 补齐。"""
    d = d or {}
    robot = JiqirenGuanli(
        name=(d.get('name') or '').strip() or None,
        model_id=_int(d.get('modelId')),
        sample_freq=_int(d.get('sampleFreq')),
        image_width=_int(d.get('imageWidth')),
        image_height=_int(d.get('imageHeight')),
        image=(d.get('image') or '').strip() or None,
    )
    streams = []
    for s in (d.get('streams') or []):
        if not isinstance(s, dict):
            continue
        streams.append(JiqirenStream(
            guanli_id=None,  # insert_full 内统一赋新业务 id
            name=(s.get('name') or '').strip() or None,
            feature=(s.get('feature') or '').strip() or None,
            decode_type=_int(s.get('decodeType')),
            decode_value=(s.get('decodeValue') or '').strip() or None,
        ))
    return robot, streams


@bp.route('/copy', methods=['POST'])
@parse_params
def copy_items():
    """按选中的主表 id 复制机器人（含从表），名称加 _copy 去重。"""
    try:
        ids = request.params.get('ids') or []
        if isinstance(ids, str):
            # 兼容 form 传来的 JSON 字符串 / 逗号串
            try:
                import json
                ids = json.loads(ids)
            except Exception:
                ids = [x for x in ids.split(',') if x]
        if not ids:
            return {"code": 1, "data": None, "message": "请先选择要复制的机器人"}
        user_id = (request.params.get('userId', '') or '').strip()
        dep_id = (request.params.get('departmentId', '') or '').strip()
        items = repo.get_by_ids(ids)
        if not items:
            return {"code": 1, "data": None, "message": "未找到选中的机器人"}
        copied = []
        for item in items:
            data = export_item(item)  # 复用导出结构做深拷贝
            data['name'] = repo.ensure_unique_name(data.get('name') or '')
            robot, streams = build_from_export(data)
            repo.insert_full(robot, streams, user_id=user_id, dep_id=dep_id)
            copied.append(guanli_to_dict(robot))
        return {"code": 0, "data": copied, "message": f"成功复制 {len(copied)} 条"}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}


@bp.route('/export', methods=['POST'])
@parse_params
def export_items():
    """按选中的主表 id 导出为 JSON（含从表）。返回纯业务数据，前端负责下载。"""
    try:
        ids = request.params.get('ids') or []
        if isinstance(ids, str):
            import json
            try:
                ids = json.loads(ids)
            except Exception:
                ids = [x for x in ids.split(',') if x]
        if not ids:
            return {"code": 1, "data": None, "message": "请先选择要导出的机器人"}
        items = repo.get_by_ids(ids)
        payload = {
            "version": 1,
            "robots": [to_display_keys(export_item(i)) for i in items],
        }
        return {"code": 0, "data": payload, "message": ""}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}


def _check_int_field(obj, key, path):
    """校验整数类字段：允许 int、整数字符串或 null；其余返回错误描述。"""
    value = obj.get(key)
    if value is None:
        return None
    if isinstance(value, bool):
        return f"{path} 必须是整数或 null"
    if isinstance(value, int):
        return None
    if isinstance(value, float) and value.is_integer():
        return None
    if isinstance(value, str):
        try:
            int(value.strip())
            return None
        except ValueError:
            pass
    return f"{path} 必须是整数或 null"


def _validate_import_payload(data):
    """按「导出」生成的 JSON 格式校验导入数据；返回错误描述，None 表示通过。

    期望结构（字段与 export_item/build_from_export 保持一致）：
    {
      "version": 1,
      "robots": [
        {
          "name": str(必填), "modelId": int|null, "sampleFreq": int|null,
          "imageWidth": int|null, "imageHeight": int|null, "image": str|null,
          "streams": [
            {"name": str(必填), "feature": str|null,
             "decodeType": int|null, "decodeValue": str|null}
          ]
        }
      ]
    }
    """
    # 兼容直接粘贴数组：视为 robots
    if isinstance(data, list):
        data = {"robots": data}
    if not isinstance(data, dict):
        return '根节点必须是对象，形如 {"version": 1, "robots": [...]}'

    version = data.get('version')
    if version is not None and (isinstance(version, bool) or not isinstance(version, int)):
        return "version 必须是整数"

    robots = data.get('robots')
    if not isinstance(robots, list):
        return "robots 必须是数组"
    if not robots:
        return "robots 不能为空，至少包含一台机器人"

    for i, robot in enumerate(robots):
        p = f"robots[{i}]"
        if not isinstance(robot, dict):
            return f"{p} 必须是对象"
        name = robot.get('name')
        if not isinstance(name, str) or not name.strip():
            return f"{p}.name 不能为空且必须是字符串"
        for key in ('modelId', 'sampleFreq', 'imageWidth', 'imageHeight'):
            err = _check_int_field(robot, key, f"{p}.{key}")
            if err:
                return err
        image = robot.get('image')
        if image is not None and not isinstance(image, str):
            return f"{p}.image 必须是字符串或 null"
        streams = robot.get('streams', [])
        if not isinstance(streams, list):
            return f"{p}.streams 必须是数组"
        for j, stream in enumerate(streams):
            sp = f"{p}.streams[{j}]"
            if not isinstance(stream, dict):
                return f"{sp} 必须是对象"
            sname = stream.get('name')
            if not isinstance(sname, str) or not sname.strip():
                return f"{sp}.name 不能为空且必须是字符串"
            feature = stream.get('feature')
            if feature is not None and not isinstance(feature, str):
                return f"{sp}.feature 必须是字符串或 null"
            err = _check_int_field(stream, 'decodeType', f"{sp}.decodeType")
            if err:
                return err
            decode_value = stream.get('decodeValue')
            if decode_value is not None and not isinstance(decode_value, str):
                return f"{sp}.decodeValue 必须是字符串或 null"
    return None


@bp.route('/import', methods=['POST'])
@parse_params
def import_items():
    """导入 JSON 文件（含从表），按导出格式严格校验字段，名称重复时加 _copy 去重。"""
    try:
        import json
        raw = request.params.get('json')
        data = raw
        if isinstance(data, str):
            data = json.loads(data)

        # 新版导出文件用页面中文标签作属性名，校验前先还原为内部英文 key；
        # 旧版英文 key 的文件不受影响（from_display_keys 只在中文 key 存在时转换）。
        if isinstance(data, list):
            for d in data:
                from_display_keys(d)
        elif isinstance(data, dict):
            for d in (data.get('robots') or []):
                from_display_keys(d)

        err = _validate_import_payload(data)
        if err:
            return {"code": 1, "data": None, "message": f"导入文件格式错误：{err}"}

        # 校验已保证是含 robots 的 dict（或兼容数组后归一化）
        robots = data if isinstance(data, list) else (data.get('robots') or [])
        user_id = (request.params.get('userId', '') or '').strip()
        dep_id = (request.params.get('departmentId', '') or '').strip()
        imported = []
        for d in robots:
            d = dict(d)
            d['name'] = repo.ensure_unique_name((d.get('name') or '').strip())
            # 导入不携带图片：无论文件里是否含"机器人图片"，一律置空
            d['image'] = None
            # 从表 topic 名称在新机器人下天然不冲突，保持原名即可
            robot, streams = build_from_export(d)
            repo.insert_full(robot, streams, user_id=user_id, dep_id=dep_id)
            imported.append(guanli_to_dict(robot))
        if not imported:
            return {"code": 1, "data": None, "message": "没有成功导入的数据"}
        return {"code": 0, "data": imported, "message": f"成功导入 {len(imported)} 条"}
    except json.JSONDecodeError:
        return {"code": 1, "data": None, "message": "JSON 格式错误，请检查"}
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
