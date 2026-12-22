"""任务动作 CRUD 接口（url_prefix=/taskaction）。

遵循项目现有约定：
  - 响应统一 {code, data, message}，code=0 成功；
  - 通过 @parse_params 合并 GET/POST 参数到 request.params；
  - 删除为逻辑删除。

业务规则：
  - skill / objecta / objectb 存的是数据字典 t_shujuzidian 的 c_paixuhao（sort_order），
    分别对应类型「采集动作」「操作物体」「操作目标」，不是字典 autoId。
  - 采集动作的中文名是模板，含占位符 {A} / {B}：
      {A} -> 操作物体选中值，{B} -> 操作目标选中值。
  - 含 {A} 时必须选操作物体；含 {B} 时必须选操作目标；不含则忽略对应字段。
  - descriptions（操作描述）= 占位符补全后的文本 + 用户补充信息，由前端生成后提交；
    后端做校验，若前端未传则按模板自动生成兜底。
"""

from flask import Blueprint, request

from app.models import Renwudongzuo
from app.repos import TaskActionRepo, DictRepo
from app.utils.utils import parse_params

bp = Blueprint('taskaction', __name__, url_prefix='/taskaction')
repo = TaskActionRepo()
dict_repo = DictRepo()

DICT_TYPE_SKILL = '采集动作'
DICT_TYPE_OBJECT_A = '操作物体'
DICT_TYPE_OBJECT_B = '操作目标'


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


def _label_map():
    """当前可见字典项 (类型, c_paixuhao) -> 中文名。

    不同字典类型的 c_paixuhao 会重复（都从 1 开始），因此必须以 (类型, code) 作为键，
    避免跨类型覆盖；用于回填显示与占位符补全。
    """
    result = {}
    try:
        for item in dict_repo.get_all():
            if item.sort_order is not None:
                result[(item.dict_type, int(item.sort_order))] = item.label_zh or ''
    except Exception:
        pass
    return result


def _dict_label(item_id, labels, expected_type):
    """按 (字典类型, c_paixuhao) 取字典项中文名；校验类型匹配。"""
    if item_id in (None, ''):
        return ''
    return labels.get((expected_type, int(item_id)), '')


def _fill_template(template, objecta_label, objectb_label):
    text = template or ''
    text = text.replace('{A}', objecta_label or '')
    text = text.replace('{B}', objectb_label or '')
    return text


def item_to_dict(item, labels=None):
    if item is None:
        return None
    labels = labels if labels is not None else _label_map()
    template = _dict_label(item.skill, labels, DICT_TYPE_SKILL)
    objecta_label = _dict_label(item.objecta, labels, DICT_TYPE_OBJECT_A)
    objectb_label = _dict_label(item.objectb, labels, DICT_TYPE_OBJECT_B)
    return {
        "id": item.id,
        "skill": item.skill,
        "objecta": item.objecta,
        "objectb": item.objectb,
        "skillLabel": template,
        "objectaLabel": objecta_label,
        "objectbLabel": objectb_label,
        "descriptions": item.descriptions or '',
        "createdOn": _format_datetime(item.createdOn),
    }


@bp.route('/list', methods=['GET', 'POST'])
def list_items():
    try:
        labels = _label_map()
        data = [item_to_dict(i, labels) for i in repo.get_all()]
        return {"code": 0, "data": data, "message": ""}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}


@bp.route('/get', methods=['GET'])
def get_item():
    try:
        item_id = request.args.get('id', '')
        item = repo.get_by_id(item_id)
        return {"code": 0, "data": item_to_dict(item), "message": ""}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}


def _resolve_payload(params):
    """校验并解析新增/编辑表单，返回 (payload, error_message)。"""
    skill_id = _int(params.get('skill'))
    if not skill_id:
        return None, "请选择采集动作"

    labels = _label_map()
    template = _dict_label(skill_id, labels, DICT_TYPE_SKILL)
    if not template:
        return None, "采集动作无效"

    has_a = '{A}' in template
    has_b = '{B}' in template

    objecta_id = _int(params.get('objecta'))
    objectb_id = _int(params.get('objectb'))
    if has_a and not objecta_id:
        return None, "该采集动作含 {A}，请选择操作物体"
    if has_b and not objectb_id:
        return None, "该采集动作含 {B}，请选择操作目标"
    if has_a and not _dict_label(objecta_id, labels, DICT_TYPE_OBJECT_A):
        return None, "操作物体无效"
    if has_b and not _dict_label(objectb_id, labels, DICT_TYPE_OBJECT_B):
        return None, "操作目标无效"

    # 模板不含对应占位符时忽略该字段，避免存入无效关联
    if not has_a:
        objecta_id = None
    if not has_b:
        objectb_id = None

    objecta_label = _dict_label(objecta_id, labels, DICT_TYPE_OBJECT_A)
    objectb_label = _dict_label(objectb_id, labels, DICT_TYPE_OBJECT_B)
    auto_desc = _fill_template(template, objecta_label, objectb_label)

    descriptions = (params.get('descriptions', '') or '').strip()
    # 前端未传描述时用模板补全结果兜底；前端传入时以其为准（含补充信息）
    if not descriptions:
        descriptions = auto_desc

    payload = {
        "skill": skill_id,
        "objecta": objecta_id,
        "objectb": objectb_id,
        "descriptions": descriptions,
    }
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
        data = Renwudongzuo(**payload)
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
        payload, err = _resolve_payload(request.params)
        if err:
            return {"code": 1, "data": None, "message": err}
        user_id = (request.params.get('userId', '') or '').strip()
        result = repo.update(item_id, payload, user_id=user_id)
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
        user_id = (request.params.get('userId', '') or '').strip()
        result = repo.delete(item_id, user_id=user_id)
        return {"code": 0, "data": result, "message": ""}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}
