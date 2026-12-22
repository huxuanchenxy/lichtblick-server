import uuid
from datetime import datetime

from app.extensions import db
from app.models import Renwudongzuo

# 明道云对象编号（t_meta_entity.entityCode）：1041 -> 任务动作new
ENTITY_PREFIX = '0001041'
DEFAULT_USER_ID = '0000021-00000000000000000000000000000001'
DEFAULT_DEPARTMENT_ID = '0000022-00000000000000000000000000000001'


def _fill_system_fields(target, user_id=None, dep_id=None):
    """按明道云规范补齐系统字段，新增与修改时间一致。"""
    now = datetime.now()
    uid = user_id or DEFAULT_USER_ID
    target.createdOn = now
    target.createdBy = uid
    target.ownerUser = uid
    target.ownerDepartment = dep_id or DEFAULT_DEPARTMENT_ID
    target.modifiedOn = now
    target.modifiedBy = uid
    target.is_deleted = 0


class TaskActionRepo:
    """任务动作表 t_renwudongzuonew 数据访问层，删除为逻辑删除。"""

    def get_all(self):
        return (
            db.session.query(Renwudongzuo)
            .filter(Renwudongzuo.is_deleted == 0)
            .order_by(Renwudongzuo.id.desc())
            .all()
        )

    def get_by_id(self, item_id):
        return (
            db.session.query(Renwudongzuo)
            .filter(Renwudongzuo.id == item_id, Renwudongzuo.is_deleted == 0)
            .first()
        )

    def insert(self, data, user_id=None, dep_id=None):
        data.renwudongzuonewId = f"{ENTITY_PREFIX}-{uuid.uuid4().hex}"
        _fill_system_fields(data, user_id, dep_id)
        db.session.add(data)
        db.session.commit()
        return data

    def update(self, item_id, data, user_id=None):
        data = dict(data)
        data['modifiedBy'] = user_id or DEFAULT_USER_ID
        data['modifiedOn'] = datetime.now()
        result = (
            db.session.query(Renwudongzuo)
            .filter(Renwudongzuo.id == item_id, Renwudongzuo.is_deleted == 0)
            .update(data)
        )
        db.session.commit()
        return result

    def delete(self, item_id, user_id=None):
        data = {'is_deleted': 1, 'modifiedBy': user_id or DEFAULT_USER_ID, 'modifiedOn': datetime.now()}
        return self.update(item_id, data, user_id=user_id)
