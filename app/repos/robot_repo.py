import uuid
from datetime import datetime

from app.extensions import db
from app.models import JiqirenGuanli, JiqirenStream

# 明道云对象编号（t_meta_entity.entityCode）：1038=机器人管理，1039=机器人Stream
GUANLI_ENTITY_PREFIX = '0001038'
STREAM_ENTITY_PREFIX = '0001039'
DEFAULT_USER_ID = '0000021-00000000000000000000000000000001'
DEFAULT_DEPARTMENT_ID = '0000022-00000000000000000000000000000001'


def _user_fields(target, user_id=None, dep_id=None, with_owner=True):
    """按明道云规范补齐系统字段；user_id/dep_id 为真值时用之，否则回退默认值。"""
    now = datetime.now()
    uid = user_id or DEFAULT_USER_ID
    target.createdOn = now
    target.createdBy = uid
    target.modifiedOn = now
    target.modifiedBy = uid
    if with_owner:
        target.ownerUser = uid
        target.ownerDepartment = dep_id or DEFAULT_DEPARTMENT_ID


class RobotRepo:
    """机器人管理（主）+ 数据流（从）数据访问层，删除均为逻辑删除。"""

    # ---------- 主表 ----------
    def get_all(self):
        return (
            db.session.query(JiqirenGuanli)
            .filter(JiqirenGuanli.is_deleted == 0)
            .order_by(JiqirenGuanli.id)
            .all()
        )

    def get_by_id(self, item_id):
        return (
            db.session.query(JiqirenGuanli)
            .filter(JiqirenGuanli.id == item_id, JiqirenGuanli.is_deleted == 0)
            .first()
        )

    def get_by_business_id(self, guanli_id):
        return (
            db.session.query(JiqirenGuanli)
            .filter(JiqirenGuanli.jiqirenguanliId == guanli_id, JiqirenGuanli.is_deleted == 0)
            .first()
        )

    def name_exists(self, name, exclude_id=None):
        """机器人名称全局查重（排除逻辑删除；exclude_id 用于编辑时排除自身）。"""
        query = db.session.query(JiqirenGuanli.id).filter(
            JiqirenGuanli.name == name, JiqirenGuanli.is_deleted == 0
        )
        if exclude_id not in (None, ''):
            query = query.filter(JiqirenGuanli.id != exclude_id)
        return query.first() is not None

    def insert(self, data, user_id=None, dep_id=None):
        data.jiqirenguanliId = f"{GUANLI_ENTITY_PREFIX}-{uuid.uuid4().hex}"
        _user_fields(data, user_id, dep_id, with_owner=True)
        data.is_deleted = 0
        db.session.add(data)
        db.session.commit()
        return data

    def update(self, item_id, data, user_id=None):
        data['modifiedBy'] = user_id or DEFAULT_USER_ID
        data['modifiedOn'] = datetime.now()
        result = (
            db.session.query(JiqirenGuanli)
            .filter(JiqirenGuanli.id == item_id, JiqirenGuanli.is_deleted == 0)
            .update(data)
        )
        db.session.commit()
        return result

    def delete(self, item_id):
        """逻辑删除主表，并级联逻辑删除其所有从表记录（按业务 ID 关联）。"""
        item = self.get_by_id(item_id)
        if not item:
            return 0
        now = datetime.now()
        item.is_deleted = 1
        item.modifiedOn = now
        (
            db.session.query(JiqirenStream)
            .filter(
                JiqirenStream.guanli_id == item.jiqirenguanliId,
                JiqirenStream.is_deleted == 0,
            )
            .update({'is_deleted': 1, 'modifiedOn': now})
        )
        db.session.commit()
        return 1

    # ---------- 从表 ----------
    def get_streams(self, guanli_id):
        return (
            db.session.query(JiqirenStream)
            .filter(
                JiqirenStream.guanli_id == guanli_id,
                JiqirenStream.is_deleted == 0,
            )
            .order_by(JiqirenStream.id)
            .all()
        )

    def get_stream_by_id(self, stream_id):
        return (
            db.session.query(JiqirenStream)
            .filter(JiqirenStream.id == stream_id, JiqirenStream.is_deleted == 0)
            .first()
        )

    def stream_name_exists(self, guanli_id, name, exclude_id=None):
        """topic 名称查重：同一机器人（guanli_id）范围内唯一，排除逻辑删除；exclude_id 用于编辑排除自身。"""
        query = db.session.query(JiqirenStream.id).filter(
            JiqirenStream.guanli_id == guanli_id,
            JiqirenStream.name == name,
            JiqirenStream.is_deleted == 0,
        )
        if exclude_id not in (None, ''):
            query = query.filter(JiqirenStream.id != exclude_id)
        return query.first() is not None

    def insert_stream(self, data, user_id=None):
        data.jiqirenStreamId = f"{STREAM_ENTITY_PREFIX}-{uuid.uuid4().hex}"
        _user_fields(data, user_id, None, with_owner=False)
        data.is_deleted = 0
        db.session.add(data)
        db.session.commit()
        return data

    def update_stream(self, stream_id, data, user_id=None):
        data['modifiedBy'] = user_id or DEFAULT_USER_ID
        data['modifiedOn'] = datetime.now()
        result = (
            db.session.query(JiqirenStream)
            .filter(JiqirenStream.id == stream_id, JiqirenStream.is_deleted == 0)
            .update(data)
        )
        db.session.commit()
        return result

    def delete_stream(self, stream_id):
        return self.update_stream(stream_id, {'is_deleted': 1})
