import uuid
from datetime import datetime

from sqlalchemy import func, or_

from app.extensions import db
from app.models import DictItem

# 明道云对象编号（见 t_meta_entity.entityCode）：
#   1037 -> 数据字典 shujuzidianId 前缀；21 -> 用户；22 -> 部门
DICT_ENTITY_PREFIX = '0001037'
DEFAULT_USER_ID = '0000021-00000000000000000000000000000001'
DEFAULT_DEPARTMENT_ID = '0000022-00000000000000000000000000000001'


class DictRepo:
    """数据字典数据访问层。删除采用逻辑删除（is_deleted=1）。"""

    @staticmethod
    def _visible_condition():
        """是否显示：c_shifouxianshi=1 显示，0 不显示；NULL 兼容为显示（存量数据）。"""
        return or_(DictItem.is_visible == 1, DictItem.is_visible.is_(None))

    def get_all(self, dict_type=None):
        # 只返回未删除且「显示」的字典项；隐藏项（0）不出现在前端页面。
        query = db.session.query(DictItem).filter(
            DictItem.is_deleted == 0,
            self._visible_condition(),
        )
        if dict_type:
            query = query.filter(DictItem.dict_type == dict_type)
        return query.order_by(DictItem.dict_type, DictItem.sort_order, DictItem.id).all()

    def get_types(self):
        rows = (
            db.session.query(DictItem.dict_type)
            .filter(DictItem.is_deleted == 0, self._visible_condition())
            .distinct()
            .order_by(DictItem.dict_type)
            .all()
        )
        return [r[0] for r in rows]

    def get_by_id(self, item_id):
        return (
            db.session.query(DictItem)
            .filter(DictItem.id == item_id, DictItem.is_deleted == 0)
            .first()
        )

    def get_by_type_and_label(self, dict_type, label_zh, exclude_id=None):
        """按「类型 + 中文名」判断重复（逻辑删除的记录不参与查重）。"""
        query = db.session.query(DictItem).filter(
            DictItem.dict_type == dict_type,
            DictItem.label_zh == label_zh,
            DictItem.is_deleted == 0,
        )
        if exclude_id is not None:
            query = query.filter(DictItem.id != exclude_id)
        return query.first()

    def get_next_code(self, dict_type):
        """生成该类型下的下一个 code（c_paixuhao）：首个为 1，之后依次 +1。

        只在未逻辑删除的记录里取最大值，因此删除记录不会留下空号；
        逻辑删除的记录不参与计算，避免与已删除数据冲突。
        """
        max_code = (
            db.session.query(func.max(DictItem.sort_order))
            .filter(DictItem.dict_type == dict_type, DictItem.is_deleted == 0)
            .scalar()
        )
        return int(max_code or 0) + 1

    def insert(self, data):
        """新增：参照明道云表（如 t_caijirenwu）的存储方式补齐系统字段。

        - 业务主键 shujuzidianId = 对象编号前缀(0001037) + 32 位 guid
        - 创建人/所有人/修改人取当前登录用户 userId（前端传入），缺省回退到默认用户
        - 所属部门取当前登录用户 departmentId（前端传入），缺省回退到默认部门
        """
        # 新增字典项一律显示：c_shifouxianshi 强制置 1（该字段不允许前端指定）
        data.is_visible = 1
        if not getattr(data, 'shujuzidianId', None):
            data.shujuzidianId = f"{DICT_ENTITY_PREFIX}-{uuid.uuid4().hex}"
        now = datetime.now()
        if not getattr(data, 'createdOn', None):
            data.createdOn = now
        # 创建人 / 所有人 / 修改人：用当前登录用户，缺省回退默认用户
        user_id = getattr(data, 'createdBy', None) or DEFAULT_USER_ID
        data.createdBy = user_id
        data.ownerUser = getattr(data, 'ownerUser', None) or user_id
        data.ownerDepartment = getattr(data, 'ownerDepartment', None) or DEFAULT_DEPARTMENT_ID
        data.modifiedBy = getattr(data, 'modifiedBy', None) or user_id
        # 新增与修改时间一致
        data.modifiedOn = getattr(data, 'modifiedOn', None) or now
        db.session.add(data)
        db.session.commit()
        return data

    def update(self, item_id, data):
        # 参照明道云：修改时刷新 modifiedBy / modifiedOn，创建人、所有人保持不变。
        modified_by = data.pop('modifiedBy', None) or DEFAULT_USER_ID
        data['modifiedBy'] = modified_by
        data['modifiedOn'] = datetime.now()
        result = (
            db.session.query(DictItem)
            .filter(DictItem.id == item_id, DictItem.is_deleted == 0)
            .update(data)
        )
        db.session.commit()
        return result

    def delete(self, item_id):
        return self.update(item_id, {"is_deleted": 1})
