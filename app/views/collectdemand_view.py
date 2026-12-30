"""采集需求 CRUD 接口（url_prefix=/collectdemand）。

对应明道云表 t_caijixuqiu（entityCode 1036）。
遵循项目现有约定：
  - 响应统一 {code, data, message}，code=0 成功；
  - 通过 @parse_params 合并 GET/POST 参数到 request.params；
  - 业务 ID caijixuqiuId 为明道云 GUID（0001036-...），与自增 autoId 一并支持查询；
  - 任务类型 c_renwuleixing 存数据字典 t_shujuzidian 中「任务类型」的 c_paixuhao，
    返回时附带 taskTypeLabel 字典名称；删除为逻辑删除。
"""

import json
import math
from datetime import date, datetime

from flask import Blueprint, request

from app.models import Caijixuqiu
from app.repos import CollectDemandRepo, DictRepo
from app.utils.utils import parse_params

bp = Blueprint('collectdemand', __name__, url_prefix='/collectdemand')
repo = CollectDemandRepo()
dict_repo = DictRepo()

DICT_TYPE_TASK = '任务类型'
ADMIN_ROLE_ID = '0000023-00000000000000000000000000000001'
ADMIN_ROLE_NAMES = {'管理员角色', '系统管理员', '管理员'}


def _is_admin(params):
    """判断当前登录角色是否为管理员（前端传 isAdmin / roleNames / roleId）。"""
    raw = params.get('isAdmin')
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return bool(raw)
    if isinstance(raw, str):
        s = raw.strip().lower()
        if s in ('1', 'true', 'yes'):
            return True
        if s in ('0', 'false', 'no'):
            return False
    names = params.get('roleNames')
    if isinstance(names, str):
        try:
            names = json.loads(names)
        except Exception:
            names = [x for x in names.split(',') if x]
    if isinstance(names, list) and any(str(n).strip() in ADMIN_ROLE_NAMES for n in names):
        return True
    return str(params.get('roleId') or '').strip() == ADMIN_ROLE_ID

# API 字段（camelCase）-> ORM 字段（snake_case）
TEXT_FIELDS = {
    'name': 'name',
    'taskDesc': 'task_desc',
    'targetObject': 'target_object',
    'targetLocation': 'target_location',
    'initialState': 'initial_state',
    'successCriteria': 'success_criteria',
    'lighting': 'lighting',
    'collectProcess': 'collect_process',
}
INT_FIELDS = {
    'taskType': 'task_type',
    'dataDuration': 'data_duration',
    'avgEpisodeDuration': 'avg_episode_duration',
    'collectorCount': 'collector_count',
}
# 遮挡比例对应数据库 c_zhedangbili DECIMAL(18,6)，按小数处理
FLOAT_FIELDS = {
    'background': 'background',
}

# 导入/导出 JSON 使用页面表单上的中文标签作为属性名，方便用户对照阅读。
# 顶层 version / demands 是数据包结构字段，页面没有对应标签，保持英文；
# 内部业务代码（增删改查）仍统一使用英文 key，故只在进出口做转换。
EXPORT_LABELS = (
    ('name', '采集需求名称'),
    ('taskType', '任务类型'),
    ('taskDesc', '任务描述'),
    ('expectedDate', '期望完成时间'),
    ('successCriteria', '任务目标'),
    ('targetObject', '操作目标'),
    ('targetLocation', '目标位置'),
    ('initialState', '初始状态'),
    ('lighting', '光照范围'),
    ('background', '遮挡比例'),
    ('dataDuration', '数据时长'),
    ('avgEpisodeDuration', '平均单挑时长'),
    ('collectProcess', '采集流程'),
    ('collectorCount', '采集员数量'),
)

# 中文标签别名（手工整理文件时容错），导入时统一归一到 EXPORT_LABELS 的标准标签
EXPORT_LABEL_ALIASES = {
    '遮挡比例 / 背景': '遮挡比例',
    '遮挡比例/背景': '遮挡比例',
    '遮挡比例（背景）': '遮挡比例',
    '平均单条时长': '平均单挑时长',
}


def _int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _format_datetime(value):
    if not value:
        return ''
    try:
        return value.strftime('%Y-%m-%d %H:%M:%S')
    except (AttributeError, TypeError):
        return str(value)


def _task_type_map():
    """「任务类型」字典 c_paixuhao -> 中文名，按类型过滤避免跨类型 code 冲突。"""
    result = {}
    for item in dict_repo.get_all(DICT_TYPE_TASK):
        if item.sort_order is not None:
            result[int(item.sort_order)] = item.label_zh or ''
    return result


def _parse_date(value):
    """把 'YYYY-MM-DD'（或 datetime/date）解析为 date；空值返回 None；非法返回 False。"""
    if value is None or value == '':
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.strptime(text[:10], '%Y-%m-%d').date()
    except ValueError:
        return False


def item_to_dict(item, task_types=None, department_names=None):
    if item is None:
        return None
    task_types = task_types if task_types is not None else _task_type_map()
    department_names = department_names if department_names is not None else repo.get_department_map()
    td = item.expected_date
    owner_department = item.ownerDepartment or ''
    return {
        "id": item.id,
        "caijixuqiuId": item.caijixuqiuId,
        "name": item.name or '',
        "taskType": item.task_type,
        "taskTypeLabel": task_types.get(item.task_type, ''),
        "taskDesc": item.task_desc or '',
        "expectedDate": td.strftime('%Y-%m-%d') if td else '',
        "targetObject": item.target_object or '',
        "targetLocation": item.target_location or '',
        "initialState": item.initial_state or '',
        "successCriteria": item.success_criteria or '',
        "lighting": item.lighting or '',
        "background": float(item.background) if item.background is not None else None,
        "dataDuration": item.data_duration,
        "avgEpisodeDuration": item.avg_episode_duration,
        "collectProcess": item.collect_process or '',
        "collectorCount": item.collector_count,
        "createdOn": _format_datetime(item.createdOn),
        "ownerDepartment": owner_department,
        "departmentName": department_names.get(owner_department, ''),
    }


# ---------------- 导入 / 导出 JSON（中文标签 key） ----------------

def _task_type_name_to_code(value):
    """「任务类型」字典 name（中文名/英文名/code）还原成 c_paixuhao。
    已是数字或无法匹配时原样返回，由 _resolve_payload 做最终校验。
    """
    if value is None or value == '':
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    text = str(value).strip()
    if text.lstrip('-').isdigit():
        return text
    name_to_code = {}
    for item in dict_repo.get_all(DICT_TYPE_TASK):
        if item.sort_order is None:
            continue
        for label in (item.label_zh, item.label_en, item.sort_order):
            if label is not None and str(label).strip():
                name_to_code[str(label).strip().lower()] = int(item.sort_order)
    return name_to_code.get(text.lower(), value)


def to_display_keys(d, task_types=None):
    """内部英文 key -> 页面中文标签 key（仅用于导出文件显示）。
    任务类型取字典中文名而非 c_paixuhao，不含 id / 系统字段。
    """
    task_types = task_types if task_types is not None else _task_type_map()
    out = {}
    for en, zh in EXPORT_LABELS:
        val = d.get(en)
        if en == 'taskType' and val is not None and val != '':
            val = task_types.get(int(val), val) if str(val).lstrip('-').isdigit() else val
        out[zh] = '' if val is None else val
    return out


def from_display_keys(d):
    """导入时把中文标签 key 还原成内部英文 key；兼容英文 key 的旧格式。
    任务类型的字典中文名还原成 c_paixuhao，以便入库和通过字段校验。
    """
    if not isinstance(d, dict):
        return d
    normalized = {}
    for k, v in d.items():
        key = str(k).strip()
        key = EXPORT_LABEL_ALIASES.get(key, key)
        normalized[key] = v
    for en, zh in EXPORT_LABELS:
        if zh in normalized and en not in normalized:
            normalized[en] = normalized.pop(zh)
    if 'taskType' in normalized:
        normalized['taskType'] = _task_type_name_to_code(normalized.get('taskType'))
    return normalized


def _friendly_error(err):
    """把校验错误里的英文 API key 换成页面中文标签，方便用户定位。"""
    if not err:
        return err
    for en, zh in EXPORT_LABELS:
        err = err.replace(en, zh)
    return err


@bp.route('/export', methods=['POST'])
@parse_params
def export_items():
    """导出 JSON：必须勾选记录，按选中 id 导出；key 为页面中文标签。"""
    try:
        ids = request.params.get('ids') or []
        if isinstance(ids, str):
            try:
                ids = json.loads(ids)
            except Exception:
                ids = [x for x in ids.split(',') if x]
        if not ids:
            return {"code": 1, "data": None, "message": "请先选择要导出的采集需求"}
        items = repo.get_by_ids(ids)
        if not items:
            return {"code": 1, "data": None, "message": "未找到可导出的采集需求"}
        task_types = _task_type_map()
        payload = {
            "version": 1,
            "demands": [to_display_keys(item_to_dict(i, task_types), task_types) for i in items],
        }
        return {"code": 0, "data": payload, "message": ""}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}


@bp.route('/import', methods=['POST'])
@parse_params
def import_items():
    """导入由「导出」生成的 JSON 文件（中文标签 key），逐条校验后批量入库。"""
    try:
        raw = request.params.get('json')
        data = json.loads(raw) if isinstance(raw, str) else raw
        if isinstance(data, list):
            records = data
        elif isinstance(data, dict):
            records = data.get('demands')
            if records is None:
                records = data.get('采集需求')
        else:
            records = None
        if not isinstance(records, list):
            return {"code": 1, "data": None, "message": "导入文件格式错误：缺少 demands 数组"}
        if not records:
            return {"code": 1, "data": None, "message": "导入文件没有可导入的数据"}

        # 先全量校验，避免部分记录入库后失败留下脏数据
        payloads = []
        for i, rec in enumerate(records):
            d = from_display_keys(rec)
            if not isinstance(d, dict):
                return {"code": 1, "data": None, "message": f"第 {i + 1} 条记录必须是对象"}
            payload, err = _resolve_payload(d)
            if err:
                return {"code": 1, "data": None,
                        "message": f"第 {i + 1} 条记录格式错误：{_friendly_error(err)}"}
            payloads.append(payload)

        user_id = (request.params.get('userId', '') or '').strip()
        dep_id = (request.params.get('departmentId', '') or '').strip()
        imported = []
        for payload in payloads:
            payload['name'] = repo.ensure_unique_name(payload['name'])
            entity = Caijixuqiu(**payload)
            repo.insert(entity, user_id=user_id, dep_id=dep_id)
            imported.append(item_to_dict(entity))
        return {"code": 0, "data": imported, "message": f"成功导入 {len(imported)} 条"}
    except json.JSONDecodeError:
        return {"code": 1, "data": None, "message": "JSON 格式错误，请检查"}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}


@bp.route('/list', methods=['GET', 'POST'])
@parse_params
def list_items():
    """采集需求列表：管理员查全部，非管理员按 ownerDepartment = depId 过滤。"""
    try:
        is_admin = _is_admin(request.params)
        owner_department = str(request.params.get('ownerDepartment', '') or '').strip()
        # 非管理员且缺少部门时禁止降级为全量查询，避免越权看到其他部门数据
        if not is_admin and not owner_department:
            return {"code": 0, "data": [], "message": ""}
        task_types = _task_type_map()
        department_names = repo.get_department_map()
        data = [item_to_dict(i, task_types, department_names) for i in repo.get_all(
            is_admin=is_admin, owner_department=owner_department or None)]
        return {"code": 0, "data": data, "message": ""}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}


def _resolve_record(item_id):
    """按业务 ID（GUID）或自增 autoId 定位记录，返回 ORM 对象或 None。"""
    item_id = str(item_id or '').strip()
    if not item_id:
        return None
    item = repo.get_by_business_id(item_id)
    if item is None and item_id.isdigit():
        item = repo.get_by_id(item_id)
    return item


@bp.route('/get', methods=['GET', 'POST'])
@parse_params
def get_item():
    """按业务 ID（GUID）获取采集需求详情；兼容自增 autoId。"""
    try:
        item_id = str(request.params.get('id', '') or '').strip()
        if not item_id:
            return {"code": 1, "data": None, "message": "缺少 id"}
        item = _resolve_record(item_id)
        if not item:
            return {"code": 1, "data": None, "message": "采集需求不存在"}
        return {"code": 0, "data": item_to_dict(item), "message": ""}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}


def _resolve_payload(params):
    """校验并解析表单，返回 (ORM 字段字典, 错误信息)。"""
    name = str(params.get('name', '') or '').strip()
    if not name:
        return None, "采集需求名称不能为空"

    task_types = _task_type_map()
    payload = {}
    for api_key, orm_key in TEXT_FIELDS.items():
        val = params.get(api_key)
        payload[orm_key] = str(val).strip() if val is not None and str(val).strip() else None

    for api_key, orm_key in INT_FIELDS.items():
        raw = params.get(api_key)
        if raw is None or raw == '':
            payload[orm_key] = None
        else:
            val = _int(raw)
            if val is None:
                if api_key == 'taskType':
                    return None, "任务类型无效"
                return None, f"{api_key} 必须是整数"
            payload[orm_key] = val

    if payload['task_type'] is not None and payload['task_type'] not in task_types:
        return None, "任务类型无效"

    for api_key, orm_key in FLOAT_FIELDS.items():
        raw = params.get(api_key)
        if raw is None or raw == '':
            payload[orm_key] = None
            continue
        if isinstance(raw, bool):
            return None, "遮挡比例 必须是数字"
        try:
            val = float(raw)
        except (TypeError, ValueError):
            return None, "遮挡比例 必须是数字"
        if not math.isfinite(val):
            return None, "遮挡比例 必须是数字"
        payload[orm_key] = val

    exp_date = _parse_date(params.get('expectedDate'))
    if exp_date is False:
        return None, "期望完成时间格式错误，应为 YYYY-MM-DD"
    payload['expected_date'] = exp_date

    return payload, None


@bp.route('/add', methods=['POST'])
@parse_params
def add_item():
    try:
        payload, err = _resolve_payload(request.params)
        if err:
            return {"code": 1, "data": None, "message": err}
        user_id = (request.params.get('userId', '') or '').strip()
        dep_id = (request.params.get('departmentId', '') or '').strip()
        data = Caijixuqiu(**payload)
        repo.insert(data, user_id=user_id, dep_id=dep_id)
        return {"code": 0, "data": item_to_dict(data), "message": ""}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}


@bp.route('/update', methods=['POST'])
@parse_params
def update_item():
    try:
        item_id = request.params.get('id', '')
        if not item_id:
            return {"code": 1, "data": None, "message": "缺少 id"}
        item = _resolve_record(item_id)
        if not item:
            return {"code": 1, "data": None, "message": "采集需求不存在"}
        payload, err = _resolve_payload(request.params)
        if err:
            return {"code": 1, "data": None, "message": err}
        user_id = (request.params.get('userId', '') or '').strip()
        result = repo.update(item.id, payload, user_id=user_id)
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
        item = _resolve_record(item_id)
        if not item:
            return {"code": 1, "data": None, "message": "采集需求不存在"}
        user_id = (request.params.get('userId', '') or '').strip()
        result = repo.delete(item.id, user_id=user_id)
        return {"code": 0, "data": result, "message": ""}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}
