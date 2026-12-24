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
            .order_by(JiqirenGuanli.id.desc())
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

    def ensure_unique_name(self, name):
        """复制/导入时用：名称已存在则追加 _copy，再冲突追加 _copy2、_copy3…"""
        if not name or not self.name_exists(name):
            return name
        candidate = f"{name}_copy"
        i = 2
        while self.name_exists(candidate):
            candidate = f"{name}_copy{i}"
            i += 1
        return candidate

    def get_by_ids(self, ids):
        """按主键批量取主表记录（排除逻辑删除），保持传入顺序无关。"""
        if not ids:
            return []
        return (
            db.session.query(JiqirenGuanli)
            .filter(JiqirenGuanli.id.in_(ids), JiqirenGuanli.is_deleted == 0)
            .all()
        )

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

    def delete_batch(self, ids):
        """按主键批量逻辑删除机器人（含级联删除其从表），单事务，返回实际删除条数。"""
        if not ids:
            return 0
        items = self.get_by_ids(ids)
        if not items:
            return 0
        now = datetime.now()
        guanli_ids = [i.jiqirenguanliId for i in items]
        for item in items:
            item.is_deleted = 1
            item.modifiedOn = now
        if guanli_ids:
            (
                db.session.query(JiqirenStream)
                .filter(
                    JiqirenStream.guanli_id.in_(guanli_ids),
                    JiqirenStream.is_deleted == 0,
                )
                .update({'is_deleted': 1, 'modifiedOn': now}, synchronize_session=False)
            )
        db.session.commit()
        return len(items)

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

    # ---------- 机器人配置（convert 用：topic 归属 + 字段映射） ----------
    def get_next_by_robot_id(self, robot_id):
        """按机器人业务 ID（jiqirenguanliId）取机器人 + 全部数据流，形状同 /robot/get 的 data。

        机器人不存在（含已逻辑删除）返回 None，由调用方决定降级。
        """
        if not robot_id:
            return None
        robot = self.get_by_business_id(robot_id)
        if robot is None:
            return None
        return {
            "id": robot.jiqirenguanliId,
            "name": robot.name,
            "modelId": robot.model_id,
            "sampleFreq": robot.sample_freq,
            "imageWidth": robot.image_width,
            "imageHeight": robot.image_height,
            "streams": [{
                "name": s.name,
                "feature": s.feature,
                "decodeType": s.decode_type,
                "decodeValue": s.decode_value,
            } for s in self.get_streams(robot.jiqirenguanliId)],
        }

    # ---------- 批量：复制 / 导入（单事务） ----------
    def insert_full(self, robot, streams, user_id=None, dep_id=None):
        """插入一台机器人及其全部导出规则（单事务）。

        robot/streams 为已构造好的 ORM 对象；本方法负责补齐业务 ID、系统字段、is_deleted。
        streams 的 guanli_id 必须已在外部指向 robot.jiqirenguanliId。
        """
        robot.jiqirenguanliId = f"{GUANLI_ENTITY_PREFIX}-{uuid.uuid4().hex}"
        _user_fields(robot, user_id, dep_id, with_owner=True)
        robot.is_deleted = 0
        db.session.add(robot)
        for s in streams:
            # 外键统一指向本方法新生成的业务 ID，调用方无需关心
            s.guanli_id = robot.jiqirenguanliId
            s.jiqirenStreamId = f"{STREAM_ENTITY_PREFIX}-{uuid.uuid4().hex}"
            _user_fields(s, user_id, None, with_owner=False)
            s.is_deleted = 0
            db.session.add(s)
        db.session.commit()
        return robot

