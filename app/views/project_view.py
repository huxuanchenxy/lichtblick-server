"""项目列表及从表 CRUD 接口（url_prefix=/project）。

对应明道云表：
  t_xiangmuliebiao     项目列表主表（entityCode 1006，业务 ID 0001006-...）
  t_xiangmuchengyuan   项目成员从表（entityCode 1030，业务 ID 0001030-...）
  t_xiangmucaijixuqiu  项目采集需求从表（entityCode 1042，业务 ID 0001042-...）
  t_xiangmurenwudongzuo 项目任务动作从表（entityCode 1043，业务 ID 0001043-...）

遵循项目现有约定：
  - 响应统一 {code, data, message}，code=0 成功；
  - @parse_params 合并 GET/POST 参数到 request.params；
  - 业务 ID 优先，兼容自增 autoId；删除为逻辑删除（主从级联）；
  - 用户/采集需求选项按当前角色过滤：管理员查全部，非管理员按 depId=ownerDepartment 筛选；
  - 任务动作逻辑同 /taskaction：字典 c_paixuhao、{A}/{B} 占位符校验与描述补全。
"""

import json
import math
from datetime import date, datetime

from flask import Blueprint, request

from app.models import Xiangmuliebiao
from app.repos import DictRepo, ProjectRepo
from app.utils.utils import parse_params

bp = Blueprint('project', __name__, url_prefix='/project')
repo = ProjectRepo()
dict_repo = DictRepo()

DICT_TYPE_TASK = '任务类型'
DICT_TYPE_SKILL = '采集动作'
DICT_TYPE_OBJECT_A = '操作物体'
DICT_TYPE_OBJECT_B = '操作目标'
ADMIN_ROLE_ID = '0000023-00000000000000000000000000000001'
ADMIN_ROLE_NAMES = {'管理员角色', '系统管理员', '管理员'}

# 项目采集需求从表字段（API camelCase -> ORM snake_case）
DEMAND_TEXT_FIELDS = {
    'taskDesc': 'task_desc',
    'targetObject': 'target_object',
    'targetLocation': 'target_location',
    'initialState': 'initial_state',
    'successCriteria': 'success_criteria',
    'lighting': 'lighting',
    'collectProcess': 'collect_process',
}
DEMAND_INT_FIELDS = {
    'taskType': 'task_type',
    'dataDuration': 'data_duration',
    'avgEpisodeDuration': 'avg_episode_duration',
    'collectorCount': 'collector_count',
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


def _action_label_map():
    """任务动作相关字典 (类型, c_paixuhao) -> 中文名，避免跨类型 code 冲突。"""
    result = {}
    for item in dict_repo.get_all():
        if item.sort_order is not None:
            result[(item.dict_type, int(item.sort_order))] = item.label_zh or ''
    return result


def _dict_label(item_id, labels, expected_type):
    """按 (字典类型, c_paixuhao) 取中文名。"""
    if item_id in (None, ''):
        return ''
    try:
        return labels.get((expected_type, int(item_id)), '')
    except (TypeError, ValueError):
        return ''


def _fill_template(template, objecta_label, objectb_label):
    text = template or ''
    return text.replace('{A}', objecta_label or '').replace('{B}', objectb_label or '')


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


def _missing_department(params):
    """非管理员且缺少部门时禁止降级为全量查询，避免越权看到其他部门数据。"""
    if _is_admin(params):
        return False
    return not str(params.get('ownerDepartment', '') or '').strip()


def _resolve_record(item_id):
    """按业务 ID（GUID）或自增 autoId 定位项目主表记录。"""
    item_id = str(item_id or '').strip()
    if not item_id:
        return None
    item = repo.get_by_business_id(item_id)
    if item is None and item_id.isdigit():
        item = repo.get_by_id(item_id)
    return item


def member_to_dict(item):
    return {
        'id': item.id,
        'xiangmuchengyuanId': item.xiangmuchengyuanId,
        'memberId': item.member_id or '',
        'memberName': item.member_name or '',
    }


def demand_to_dict(item, task_types=None):
    task_types = task_types if task_types is not None else _task_type_map()
    return {
        'id': item.id,
        'xiangmucaijixuqiuId': item.xiangmucaijixuqiuId,
        'taskType': item.task_type,
        'taskTypeLabel': task_types.get(item.task_type, ''),
        'taskDesc': item.task_desc or '',
        'expectedDate': item.expected_date.strftime('%Y-%m-%d') if item.expected_date else '',
        'targetObject': item.target_object or '',
        'targetLocation': item.target_location or '',
        'initialState': item.initial_state or '',
        'successCriteria': item.success_criteria or '',
        'dataDuration': item.data_duration,
        'avgEpisodeDuration': item.avg_episode_duration,
        'collectProcess': item.collect_process or '',
        'collectorCount': item.collector_count,
        'lighting': item.lighting or '',
        'background': float(item.background) if item.background is not None else None,
    }


def task_action_to_dict(item, labels=None):
    labels = labels if labels is not None else _action_label_map()
    return {
        'id': item.id,
        'xiangmurenwudongzuoId': item.xiangmurenwudongzuoId,
        'skill': item.skill,
        'objecta': item.objecta,
        'objectb': item.objectb,
        'skillLabel': _dict_label(item.skill, labels, DICT_TYPE_SKILL),
        'objectaLabel': _dict_label(item.objecta, labels, DICT_TYPE_OBJECT_A),
        'objectbLabel': _dict_label(item.objectb, labels, DICT_TYPE_OBJECT_B),
        'descriptions': item.descriptions or '',
        'createdOn': _format_datetime(item.createdOn),
    }


def project_to_dict(item, member_count=0, demand_count=0, department_names=None):
    owner_department = item.ownerDepartment or ''
    if department_names is None:
        department_names = repo.get_department_map()
    return {
        'id': item.id,
        'projectId': item.xiangmuliebiaoId,
        'name': item.name or '',
        'description': item.description or '',
        'ownerDepartment': owner_department,
        'departmentName': department_names.get(owner_department, ''),
        'createdOn': _format_datetime(item.createdOn),
        'memberCount': member_count,
        'demandCount': demand_count,
    }


def _resolve_main_payload(params):
    """校验并解析项目主表字段，返回 (payload, 错误信息)。"""
    name = str(params.get('name', '') or '').strip()
    if not name:
        return None, '项目名称不能为空'
    return {
        'name': name,
        'description': str(params.get('description', '') or '').strip() or None,
    }, None


def _resolve_task_action(raw, index, labels):
    """校验单条项目任务动作，逻辑同 /taskaction 的 _resolve_payload。"""
    prefix = f'第 {index + 1} 条任务动作'
    if not isinstance(raw, dict):
        return None, f'{prefix}格式错误'
    skill_id = _int(raw.get('skill'))
    if not skill_id:
        return None, f'{prefix}：请选择采集动作模版'
    template = _dict_label(skill_id, labels, DICT_TYPE_SKILL)
    if not template:
        return None, f'{prefix}：采集动作模版无效'

    has_a = '{A}' in template
    has_b = '{B}' in template
    objecta_id = _int(raw.get('objecta'))
    objectb_id = _int(raw.get('objectb'))
    if has_a and not objecta_id:
        return None, f'{prefix}：该模版含 {{A}}，请选择操作物体'
    if has_b and not objectb_id:
        return None, f'{prefix}：该模版含 {{B}}，请选择操作目标'
    if has_a and not _dict_label(objecta_id, labels, DICT_TYPE_OBJECT_A):
        return None, f'{prefix}：操作物体无效'
    if has_b and not _dict_label(objectb_id, labels, DICT_TYPE_OBJECT_B):
        return None, f'{prefix}：操作目标无效'
    if not has_a:
        objecta_id = None
    if not has_b:
        objectb_id = None

    objecta_label = _dict_label(objecta_id, labels, DICT_TYPE_OBJECT_A)
    objectb_label = _dict_label(objectb_id, labels, DICT_TYPE_OBJECT_B)
    auto_desc = _fill_template(template, objecta_label, objectb_label)
    descriptions = str(raw.get('descriptions', '') or '').strip() or auto_desc
    return {
        'skill': skill_id,
        'objecta': objecta_id,
        'objectb': objectb_id,
        'descriptions': descriptions,
    }, None


def _resolve_children(params):
    """校验并解析从表数据，返回 (members, demands, task_actions, 错误信息)。"""
    raw_members = params.get('members') or []
    raw_demands = params.get('demands') or []
    raw_actions = params.get('taskActions') or []
    for key, value in (('项目成员', raw_members), ('项目采集需求', raw_demands), ('项目任务动作', raw_actions)):
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except Exception:
                return None, None, None, f'{key}格式错误'
            if key == '项目成员':
                raw_members = value
            elif key == '项目采集需求':
                raw_demands = value
            else:
                raw_actions = value
    if not isinstance(raw_members, list) or not isinstance(raw_demands, list) or not isinstance(raw_actions, list):
        return None, None, None, '项目从表数据必须是数组'
    if len(raw_demands) > 1:
        return None, None, None, '项目采集需求为一对一引用，只能选择一条'

    members = []
    seen = set()
    for i, m in enumerate(raw_members):
        if not isinstance(m, dict):
            return None, None, None, f'第 {i + 1} 位项目成员格式错误'
        member_id = str(m.get('memberId') or '').strip()
        if not member_id:
            return None, None, None, f'第 {i + 1} 位项目成员缺少 userId'
        if member_id in seen:
            continue
        seen.add(member_id)
        members.append({
            'memberId': member_id,
            'memberName': str(m.get('memberName') or '').strip(),
        })

    task_types = _task_type_map()
    demands = []
    for i, d in enumerate(raw_demands):
        if not isinstance(d, dict):
            return None, None, None, f'第 {i + 1} 条项目采集需求格式错误'
        payload = {}
        for api_key, orm_key in DEMAND_TEXT_FIELDS.items():
            val = d.get(api_key)
            payload[orm_key] = str(val).strip() if val is not None and str(val).strip() else None
        for api_key, orm_key in DEMAND_INT_FIELDS.items():
            raw = d.get(api_key)
            if raw is None or raw == '':
                payload[orm_key] = None
            else:
                val = _int(raw)
                if val is None:
                    return None, None, None, f'第 {i + 1} 条项目采集需求：{api_key} 必须是整数'
                payload[orm_key] = val
        if payload['task_type'] is not None and payload['task_type'] not in task_types:
            return None, None, None, f'第 {i + 1} 条项目采集需求：任务类型无效'
        raw_bg = d.get('background')
        if raw_bg is None or raw_bg == '':
            payload['background'] = None
        else:
            if isinstance(raw_bg, bool):
                return None, None, None, f'第 {i + 1} 条项目采集需求：遮挡比例 必须是数字'
            try:
                bg = float(raw_bg)
            except (TypeError, ValueError):
                return None, None, None, f'第 {i + 1} 条项目采集需求：遮挡比例 必须是数字'
            if not math.isfinite(bg):
                return None, None, None, f'第 {i + 1} 条项目采集需求：遮挡比例 必须是数字'
            payload['background'] = bg
        exp_date = _parse_date(d.get('expectedDate'))
        if exp_date is False:
            return None, None, None, f'第 {i + 1} 条项目采集需求：期望完成时间格式错误，应为 YYYY-MM-DD'
        payload['expected_date'] = exp_date
        demands.append(payload)

    action_labels = _action_label_map() if raw_actions else {}
    task_actions = []
    for i, a in enumerate(raw_actions):
        payload, err = _resolve_task_action(a, i, action_labels)
        if err:
            return None, None, None, err
        task_actions.append(payload)
    return members, demands, task_actions, None


@bp.route('/list', methods=['GET', 'POST'])
@parse_params
def list_items():
    """项目列表：管理员查全部，非管理员按 ownerDepartment = depId 过滤。"""
    try:
        if _missing_department(request.params):
            return {'code': 0, 'data': [], 'message': ''}
        owner_department = None
        if not _is_admin(request.params):
            owner_department = str(request.params.get('ownerDepartment', '') or '').strip()
        items = repo.get_all(owner_department=owner_department or None)
        department_names = repo.get_department_map()
        data = [
            project_to_dict(i, len(repo.get_members(i.xiangmuliebiaoId)),
                            len(repo.get_demands(i.xiangmuliebiaoId)),
                            department_names=department_names)
            for i in items
        ]
        return {'code': 0, 'data': data, 'message': ''}
    except Exception as e:
        return {'code': 1, 'data': None, 'message': str(e)}


@bp.route('/get', methods=['GET', 'POST'])
@parse_params
def get_item():
    """按项目 GUID / autoId 获取主表及所有从表详情。"""
    try:
        item_id = str(request.params.get('id', '') or '').strip()
        if not item_id:
            return {'code': 1, 'data': None, 'message': '缺少 id'}
        item = _resolve_record(item_id)
        if not item:
            return {'code': 1, 'data': None, 'message': '项目不存在'}
        return {'code': 0, 'data': item_to_detail(item), 'message': ''}
    except Exception as e:
        return {'code': 1, 'data': None, 'message': str(e)}


@bp.route('/add', methods=['POST'])
@parse_params
def add_item():
    try:
        payload, err = _resolve_main_payload(request.params)
        if err:
            return {'code': 1, 'data': None, 'message': err}
        members, demands, task_actions, err = _resolve_children(request.params)
        if err:
            return {'code': 1, 'data': None, 'message': err}
        user_id = str(request.params.get('userId', '') or '').strip()
        dep_id = str(request.params.get('departmentId', '') or '').strip()
        item = Xiangmuliebiao(**payload)
        repo.insert_main(item, user_id=user_id, dep_id=dep_id)
        repo.replace_children(item.xiangmuliebiaoId, members, demands, task_actions,
                              user_id=user_id, dep_id=dep_id)
        return {'code': 0, 'data': item_to_detail(item), 'message': ''}
    except Exception as e:
        db_rollback()
        return {'code': 1, 'data': None, 'message': str(e)}


def item_to_detail(item):
    task_types = _task_type_map()
    action_labels = _action_label_map()
    data = project_to_dict(item)
    data['members'] = [member_to_dict(m) for m in repo.get_members(item.xiangmuliebiaoId)]
    data['demands'] = [demand_to_dict(d, task_types) for d in repo.get_demands(item.xiangmuliebiaoId)]
    data['taskActions'] = [task_action_to_dict(a, action_labels) for a in repo.get_task_actions(item.xiangmuliebiaoId)]
    return data


def db_rollback():
    from app.extensions import db
    db.session.rollback()


@bp.route('/update', methods=['POST'])
@parse_params
def update_item():
    try:
        item_id = request.params.get('id', '')
        if not item_id:
            return {'code': 1, 'data': None, 'message': '缺少 id'}
        item = _resolve_record(item_id)
        if not item:
            return {'code': 1, 'data': None, 'message': '项目不存在'}
        payload, err = _resolve_main_payload(request.params)
        if err:
            return {'code': 1, 'data': None, 'message': err}
        members, demands, task_actions, err = _resolve_children(request.params)
        if err:
            return {'code': 1, 'data': None, 'message': err}
        user_id = str(request.params.get('userId', '') or '').strip()
        dep_id = str(request.params.get('departmentId', '') or '').strip()
        repo.update_main(item, payload, user_id=user_id)
        repo.replace_children(item.xiangmuliebiaoId, members, demands, task_actions,
                              user_id=user_id, dep_id=dep_id)
        return {'code': 0, 'data': item_to_detail(item), 'message': ''}
    except Exception as e:
        db_rollback()
        return {'code': 1, 'data': None, 'message': str(e)}


@bp.route('/delete', methods=['POST'])
@parse_params
def delete_item():
    try:
        item_id = request.params.get('id', '')
        if not item_id:
            return {'code': 1, 'data': None, 'message': '缺少 id'}
        item = _resolve_record(item_id)
        if not item:
            return {'code': 1, 'data': None, 'message': '项目不存在'}
        user_id = str(request.params.get('userId', '') or '').strip()
        repo.delete(item, user_id=user_id)
        return {'code': 0, 'data': True, 'message': ''}
    except Exception as e:
        db_rollback()
        return {'code': 1, 'data': None, 'message': str(e)}


@bp.route('/users', methods=['GET', 'POST'])
@parse_params
def user_options():
    """t_user 用户选项：管理员查全部，非管理员按 depId=ownerDepartment 过滤。"""
    try:
        if _missing_department(request.params):
            return {'code': 0, 'data': [], 'message': ''}
        is_admin = _is_admin(request.params)
        owner_department = str(request.params.get('ownerDepartment', '') or '').strip()
        data = repo.get_user_options(is_admin=is_admin, owner_department=owner_department)
        return {'code': 0, 'data': data, 'message': ''}
    except Exception as e:
        return {'code': 1, 'data': None, 'message': str(e)}


@bp.route('/demands', methods=['GET', 'POST'])
@parse_params
def demand_options():
    """t_caijixuqiu 采集需求选项：下拉 label=name，value=主键 GUID；附带可复制字段。"""
    try:
        if _missing_department(request.params):
            return {'code': 0, 'data': [], 'message': ''}
        is_admin = _is_admin(request.params)
        owner_department = str(request.params.get('ownerDepartment', '') or '').strip()
        task_types = _task_type_map()
        data = repo.get_demand_options(is_admin=is_admin, owner_department=owner_department)
        for item in data:
            item['taskTypeLabel'] = task_types.get(item.get('taskType'), '')
        return {'code': 0, 'data': data, 'message': ''}
    except Exception as e:
        return {'code': 1, 'data': None, 'message': str(e)}
