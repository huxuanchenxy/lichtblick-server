import uuid
from datetime import datetime

from sqlalchemy import or_
from sqlalchemy import text

from app.extensions import db
from app.models import Caijixuqiu

# 明道云对象编号（t_meta_entity.entityCode）：1036 -> 采集需求
ENTITY_PREFIX = '0001036'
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


class CollectDemandRepo:
    """采集需求表 t_caijixuqiu 数据访问层，删除为逻辑删除。"""

    def get_all(self, is_admin=False, owner_department=None):
        """采集需求列表：管理员查全部；非管理员按 ownerDepartment=depId 过滤。"""
        query = db.session.query(Caijixuqiu).filter(Caijixuqiu.is_deleted == 0)
        if not is_admin and owner_department:
            query = query.filter(Caijixuqiu.ownerDepartment == owner_department)
        return query.order_by(Caijixuqiu.id.desc()).all()

    def get_by_id(self, item_id):
        return (
            db.session.query(Caijixuqiu)
            .filter(Caijixuqiu.id == item_id, Caijixuqiu.is_deleted == 0)
            .first()
        )

    def get_by_business_id(self, business_id):
        return (
            db.session.query(Caijixuqiu)
            .filter(Caijixuqiu.caijixuqiuId == business_id, Caijixuqiu.is_deleted == 0)
            .first()
        )

    def get_by_ids(self, ids):
        """按自增主键或业务 GUID 批量取记录（排除逻辑删除），用于按勾选导出。"""
        if not ids:
            return []
        int_ids, guid_ids = [], []
        for raw in ids:
            text = str(raw or '').strip()
            if not text:
                continue
            if text.isdigit():
                int_ids.append(int(text))
            else:
                guid_ids.append(text)
        conds = []
        if int_ids:
            conds.append(Caijixuqiu.id.in_(int_ids))
        if guid_ids:
            conds.append(Caijixuqiu.caijixuqiuId.in_(guid_ids))
        if not conds:
            return []
        return (
            db.session.query(Caijixuqiu)
            .filter(or_(*conds), Caijixuqiu.is_deleted == 0)
            .order_by(Caijixuqiu.id.desc())
            .all()
        )

    def name_exists(self, name, exclude_id=None):
        """采集需求名称查重（排除逻辑删除；exclude_id 用于编辑时排除自身）。"""
        query = db.session.query(Caijixuqiu.id).filter(
            Caijixuqiu.name == name, Caijixuqiu.is_deleted == 0
        )
        if exclude_id not in (None, ''):
            query = query.filter(Caijixuqiu.id != exclude_id)
        return query.first() is not None

    def ensure_unique_name(self, name):
        """导入时用：名称已存在则追加 _copy，再冲突追加 _copy2、_copy3…"""
        if not name or not self.name_exists(name):
            return name
        candidate = f"{name}_copy"
        i = 2
        while self.name_exists(candidate):
            candidate = f"{name}_copy{i}"
            i += 1
        return candidate

    def insert(self, data, user_id=None, dep_id=None):
        data.caijixuqiuId = f"{ENTITY_PREFIX}-{uuid.uuid4().hex}"
        _fill_system_fields(data, user_id, dep_id)
        db.session.add(data)
        db.session.commit()
        return data

    def update(self, item_id, data, user_id=None):
        data = dict(data)
        data['modifiedBy'] = user_id or DEFAULT_USER_ID
        data['modifiedOn'] = datetime.now()
        result = (
            db.session.query(Caijixuqiu)
            .filter(Caijixuqiu.id == item_id, Caijixuqiu.is_deleted == 0)
            .update(data)
        )
        db.session.commit()
        return result

    def delete(self, item_id, user_id=None):
        data = {'is_deleted': 1, 'modifiedBy': user_id or DEFAULT_USER_ID, 'modifiedOn': datetime.now()}
        return self.update(item_id, data, user_id=user_id)

    def get_department_map(self):
        """t_department.departmentId -> departmentName（部门 GUID 到部门名称映射）。"""
        rows = db.session.execute(text(
            "SELECT departmentId, departmentName FROM t_department WHERE isDeleted = 0"
        )).fetchall()
        return {r[0]: r[1] or '' for r in rows if r[0]}
