import uuid
from datetime import datetime

from app.extensions import db
from app.models import DictItem


class DictRepo:
    """数据字典数据访问层。删除采用逻辑删除（is_deleted=1）。"""

    def get_all(self, dict_type=None):
        query = db.session.query(DictItem).filter(DictItem.is_deleted == 0)
        if dict_type:
            query = query.filter(DictItem.dict_type == dict_type)
        return query.order_by(DictItem.dict_type, DictItem.sort_order, DictItem.id).all()

    def get_types(self):
        rows = (
            db.session.query(DictItem.dict_type)
            .filter(DictItem.is_deleted == 0)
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

    def insert(self, data):
        # 明道云表必填系统字段兜底：业务 ID 用 uuid，系统字段无登录上下文时用固定值
        if not getattr(data, 'shujuzidianId', None):
            data.shujuzidianId = uuid.uuid4().hex
        now = datetime.now()
        if not getattr(data, 'createdOn', None):
            data.createdOn = now
        if not getattr(data, 'createdBy', None):
            data.createdBy = 'dict'
        if not getattr(data, 'ownerUser', None):
            data.ownerUser = 'dict'
        if not getattr(data, 'ownerDepartment', None):
            data.ownerDepartment = 'dict'
        if not getattr(data, 'modifiedOn', None):
            data.modifiedOn = now
        if not getattr(data, 'modifiedBy', None):
            data.modifiedBy = 'dict'
        db.session.add(data)
        db.session.commit()
        return data

    def update(self, item_id, data):
        result = (
            db.session.query(DictItem)
            .filter(DictItem.id == item_id, DictItem.is_deleted == 0)
            .update(data)
        )
        db.session.commit()
        return result

    def delete(self, item_id):
        return self.update(item_id, {"is_deleted": 1})
