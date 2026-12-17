"""数据字典 CRUD 接口（url_prefix=/dict）。

遵循项目现有约定：
  - 响应统一为 {code, data, message}，code=0 成功、code=1 失败；
  - 通过 @parse_params 合并 GET/POST 参数到 request.params；
  - 删除为逻辑删除（is_deleted=1），保留记录。
"""

from flask import Blueprint, request

from app.models import DictItem
from app.repos import DictRepo
from app.utils.utils import parse_params

bp = Blueprint('dict', __name__, url_prefix='/dict')
repo = DictRepo()


def item_to_dict(item):
    """只暴露前端契约字段，避免把明道云系统字段（ownerUser 等）透出。"""
    if item is None:
        return None
    return {
        "id": item.id,
        "dict_type": item.dict_type,
        "label_zh": item.label_zh,
        "label_en": item.label_en,
        "sort_order": item.sort_order,
        "is_visible": item.is_visible,
    }


@bp.route('/list', methods=['GET', 'POST'])
@parse_params
def list_items():
    """字典项列表；可按 dictType 过滤。"""
    data = None
    code = 1
    message = ""
    try:
        dict_type = request.params.get('dictType', '') or None
        data = repo.get_all(dict_type)
        code = 0
    except Exception as e:
        message = str(e)
    # 始终返回真正的数组：models_to_json 在空列表时返回字符串 '[]'，
    # 会导致前端 Element Plus 表格对非数组调用 reduce 而报错。
    json_data = [item_to_dict(item) for item in data] if data else []
    return {"code": code, "data": json_data, "message": message}


@bp.route('/types', methods=['GET'])
def get_types():
    """返回所有已有的字典类型（去重，供前端筛选下拉使用）。"""
    data = None
    code = 1
    message = ""
    try:
        data = repo.get_types()
        code = 0
    except Exception as e:
        message = str(e)
    return {"code": code, "data": data, "message": message}


@bp.route('/get', methods=['GET'])
def get_item():
    data = None
    code = 1
    message = ""
    try:
        item_id = request.args.get('id', '')
        item = repo.get_by_id(item_id)
        data = item_to_dict(item) if item else None
        code = 0
    except Exception as e:
        message = str(e)
    return {"code": code, "data": data, "message": message}


@bp.route('/add', methods=['POST'])
@parse_params
def add_item():
    try:
        dict_type = (request.params.get('dictType', '') or '').strip()
        label_zh = (request.params.get('labelZh', '') or '').strip()
        label_en = (request.params.get('labelEn', '') or '').strip()
        if not dict_type or not label_zh:
            return {"code": 1, "data": None, "message": "类型、中文名称不能为空"}
        if repo.get_by_type_and_label(dict_type, label_zh):
            return {"code": 1, "data": None, "message": "该类型下中文名称已存在"}
        # 当前登录用户信息（前端按 About.vue 的方式用 sessionId 获取后传入），
        # 用于按lowcode表规范填 createdBy / ownerUser / ownerDepartment / modifiedBy。
        user_id = (request.params.get('userId', '') or '').strip()
        dep_id = (request.params.get('departmentId', '') or '').strip()
        # code（c_paixuhao）由后端按类型自动生成：首个为 1，之后依次 +1；
        # 不接收前端传入的 sortOrder，保证 code 不会被外部指定。
        data = DictItem(
            dict_type=dict_type,
            label_zh=label_zh,
            label_en=label_en,
            sort_order=repo.get_next_code(dict_type),
            createdBy=user_id or None,
            ownerUser=user_id or None,
            ownerDepartment=dep_id or None,
            modifiedBy=user_id or None,
        )
        repo.insert(data)
        return {"code": 0, "data": item_to_dict(data), "message": ""}
    except Exception as e:
        return {"code": 1, "data": None, "message": str(e)}


@bp.route('/update', methods=['POST'])
@parse_params
def update_item():
    try:
        item_id = request.params.get('id', '')
        dict_type = (request.params.get('dictType', '') or '').strip()
        label_zh = (request.params.get('labelZh', '') or '').strip()
        label_en = (request.params.get('labelEn', '') or '').strip()
        if not item_id:
            return {"code": 1, "data": None, "message": "缺少 id"}
        if not dict_type or not label_zh:
            return {"code": 1, "data": None, "message": "类型、中文名称不能为空"}
        if repo.get_by_type_and_label(dict_type, label_zh, exclude_id=item_id):
            return {"code": 1, "data": None, "message": "该类型下中文名称已存在"}
        # 当前登录用户，用于刷新 modifiedBy（repo.update 内统一刷新 modifiedOn）。
        user_id = (request.params.get('userId', '') or '').strip()
        # code（c_paixuhao）不可编辑：更新时不包含 sort_order，保持原有值不变。
        data = {
            "dict_type": dict_type,
            "label_zh": label_zh,
            "label_en": label_en,
            "modifiedBy": user_id or None,
        }
        result = repo.update(item_id, data)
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
