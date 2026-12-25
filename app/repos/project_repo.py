# -*- coding: utf-8 -*-
"""项目列表（t_xiangmuliebiao）及其从表查询与维护业务。

数据库会话复用 app.extensions.db，连接串来自 config.ini 的 [DATABASE]。
HTTP 入口见 app/views/other_view.py（部门项目下拉）与 app/views/project_view.py（CRUD）。
"""
import uuid
from datetime import datetime

from sqlalchemy import text

from app.extensions import db
from app.models import Xiangmuliebiao, Xiangmuchengyuan, Xiangmucaijixuqiu, Xiangmurenwudongzuo

# 明道云实体编号（t_meta_entity.entityCode）与业务 ID 前缀
ENTITY_PREFIX = '0001006'
MEMBER_PREFIX = '0001030'
DEMAND_PREFIX = '0001042'
TASK_ACTION_PREFIX = '0001043'
DEFAULT_USER_ID = '0000021-00000000000000000000000000000001'
DEFAULT_DEPARTMENT_ID = '0000022-00000000000000000000000000000001'


def _fill_system_fields(target, user_id=None, dep_id=None, with_owner=False):
    """按明道云规范补齐系统字段，新增与修改时间一致。"""
    now = datetime.now()
    uid = user_id or DEFAULT_USER_ID
    target.createdOn = now
    target.createdBy = uid
    target.modifiedOn = now
    target.modifiedBy = uid
    target.is_deleted = 0
    if with_owner:
        target.ownerUser = uid
        target.ownerDepartment = dep_id or DEFAULT_DEPARTMENT_ID


class ProjectRepo:
    """t_xiangmuliebiao 项目列表及从表成员/采集需求/任务动作数据访问层。"""

    def get_projects_by_dept(self, owner_department):
        """按部门 id 查询未删除的项目列表，返回 [{xiangmuliebiaoId, c_xiangmumingcheng}, ...]。

        只查 isDeleted = 0 的记录。
        """
        sql = """
            SELECT xiangmuliebiaoId, c_xiangmumingcheng
            FROM `lowcode_copy`.`t_xiangmuliebiao`
            WHERE ownerDepartment = :ownerDepartment AND isDeleted = 0
        """
        params = {"ownerDepartment": owner_department}

        rows = db.session.execute(text(sql), params).fetchall()
        return [
            {
                "xiangmuliebiaoId": row[0],
                "c_xiangmumingcheng": row[1],
            }
            for row in rows
        ]

    # ---------------- 主表 ----------------

    def get_all(self, owner_department=None):
        query = db.session.query(Xiangmuliebiao).filter(Xiangmuliebiao.is_deleted == 0)
        if owner_department:
            query = query.filter(Xiangmuliebiao.ownerDepartment == owner_department)
        return query.order_by(Xiangmuliebiao.id.desc()).all()

    def get_by_id(self, item_id):
        return (
            db.session.query(Xiangmuliebiao)
            .filter(Xiangmuliebiao.id == item_id, Xiangmuliebiao.is_deleted == 0)
            .first()
        )

    def get_by_business_id(self, business_id):
        return (
            db.session.query(Xiangmuliebiao)
            .filter(Xiangmuliebiao.xiangmuliebiaoId == business_id, Xiangmuliebiao.is_deleted == 0)
            .first()
        )

    def insert_main(self, data, user_id=None, dep_id=None):
        data.xiangmuliebiaoId = f"{ENTITY_PREFIX}-{uuid.uuid4().hex}"
        _fill_system_fields(data, user_id, dep_id, with_owner=True)
        db.session.add(data)
        db.session.commit()
        return data

    def update_main(self, item, payload, user_id=None):
        for key, value in payload.items():
            setattr(item, key, value)
        item.modifiedBy = user_id or DEFAULT_USER_ID
        item.modifiedOn = datetime.now()
        db.session.commit()
        return item

    # ---------------- 从表 ----------------

    def get_members(self, parent_id):
        return (
            db.session.query(Xiangmuchengyuan)
            .filter(Xiangmuchengyuan.parent_id == parent_id, Xiangmuchengyuan.is_deleted == 0)
            .order_by(Xiangmuchengyuan.id.asc())
            .all()
        )

    def get_demands(self, parent_id):
        return (
            db.session.query(Xiangmucaijixuqiu)
            .filter(Xiangmucaijixuqiu.parent_id == parent_id, Xiangmucaijixuqiu.is_deleted == 0)
            .order_by(Xiangmucaijixuqiu.id.asc())
            .all()
        )

    def get_task_actions(self, parent_id):
        return (
            db.session.query(Xiangmurenwudongzuo)
            .filter(Xiangmurenwudongzuo.parent_id == parent_id, Xiangmurenwudongzuo.is_deleted == 0)
            .order_by(Xiangmurenwudongzuo.id.asc())
            .all()
        )

    def replace_children(self, parent_id, members, demands, task_actions=None, user_id=None, dep_id=None):
        """单事务内逻辑删除旧从表并写入新从表。"""
        now = datetime.now()
        uid = user_id or DEFAULT_USER_ID
        for model in (Xiangmuchengyuan, Xiangmucaijixuqiu, Xiangmurenwudongzuo):
            (
                db.session.query(model)
                .filter(model.parent_id == parent_id, model.is_deleted == 0)
                .update({'is_deleted': 1, 'modifiedBy': uid, 'modifiedOn': now}, synchronize_session=False)
            )
        for m in members or []:
            entity = Xiangmuchengyuan(
                parent_id=parent_id,
                member_id=m.get('memberId'),
                member_name=m.get('memberName'),
            )
            entity.xiangmuchengyuanId = f"{MEMBER_PREFIX}-{uuid.uuid4().hex}"
            _fill_system_fields(entity, user_id, dep_id)
            db.session.add(entity)
        for d in demands or []:
            entity = Xiangmucaijixuqiu(parent_id=parent_id, **d)
            entity.xiangmucaijixuqiuId = f"{DEMAND_PREFIX}-{uuid.uuid4().hex}"
            _fill_system_fields(entity, user_id, dep_id)
            db.session.add(entity)
        for a in task_actions or []:
            entity = Xiangmurenwudongzuo(parent_id=parent_id, **a)
            entity.xiangmurenwudongzuoId = f"{TASK_ACTION_PREFIX}-{uuid.uuid4().hex}"
            _fill_system_fields(entity, user_id, dep_id)
            db.session.add(entity)
        db.session.commit()

    def delete(self, item, user_id=None):
        """逻辑删除主表及所有从表（单事务）。"""
        now = datetime.now()
        uid = user_id or DEFAULT_USER_ID
        parent_id = item.xiangmuliebiaoId
        updates = {'is_deleted': 1, 'modifiedBy': uid, 'modifiedOn': now}
        item.is_deleted = 1
        item.modifiedBy = uid
        item.modifiedOn = now
        for model in (Xiangmuchengyuan, Xiangmucaijixuqiu, Xiangmurenwudongzuo):
            (
                db.session.query(model)
                .filter(model.parent_id == parent_id, model.is_deleted == 0)
                .update(updates, synchronize_session=False)
            )
        db.session.commit()

    # ---------------- 选项数据（用户 / 采集需求） ----------------

    def get_user_options(self, is_admin=False, owner_department=None):
        """t_user 可选用户：管理员查全部；非管理员按 ownerDepartment = depId 过滤。

        关联 t_department 返回部门名称（ownerDepartment = departmentId）。
        """
        sql = """
            SELECT u.userId, u.userName, u.loginName, u.departmentId, u.ownerDepartment,
                   u.jobTitle, d.departmentName, oi.label
            FROM t_user u
            LEFT JOIN t_department d
              ON d.departmentId = u.ownerDepartment AND d.isDeleted = 0
            LEFT JOIN t_option_item oi
              ON oi.entityName = 'User' AND oi.fieldName = 'jobTitle'
             AND oi.value = u.jobTitle
            WHERE u.isDeleted = 0 AND u.disabled = 0
        """
        params = {}
        if not is_admin and owner_department:
            sql += " AND u.ownerDepartment = :ownerDepartment"
            params['ownerDepartment'] = owner_department
        sql += " ORDER BY u.displayOrder ASC, u.autoId ASC"
        rows = db.session.execute(text(sql), params).fetchall()
        return [
            {
                'userId': r[0] or '',
                'userName': r[1] or '',
                'loginName': r[2] or '',
                'departmentId': r[3] or '',
                'ownerDepartment': r[4] or '',
                'jobTitle': r[5],
                'departmentName': r[6] or '',
                'jobTitleLabel': r[7] or '',
            }
            for r in rows
        ]

    def get_demand_options(self, is_admin=False, owner_department=None):
        """t_caijixuqiu 可选采集需求：管理员查全部；非管理员按 ownerDepartment = depId 过滤。"""
        sql = """
            SELECT caijixuqiuId, c_caijixuqiumingcheng, c_renwuleixing, c_renwumiaoshu,
                   c_qiwangwanchengshijian, c_caozuomubiao, c_mubiaoweizhi, c_chushizhuangtai,
                   c_renwumubiao, c_shujushichang, c_pingjundantiaoshichang, c_caijiguocheng,
                   c_caijiyuanshuju, c_guangzhaofanwei, c_zhedangbili, ownerDepartment
            FROM t_caijixuqiu
            WHERE isDeleted = 0
        """
        params = {}
        if not is_admin and owner_department:
            sql += " AND ownerDepartment = :ownerDepartment"
            params['ownerDepartment'] = owner_department
        sql += " ORDER BY autoId DESC"
        rows = db.session.execute(text(sql), params).fetchall()
        result = []
        for r in rows:
            exp = r[4]
            result.append({
                'id': r[0] or '',          # 主键 GUID，下拉 value
                'name': r[1] or '',        # 采集需求名称，下拉 label
                'taskType': r[2],
                'taskDesc': r[3] or '',
                'expectedDate': exp.strftime('%Y-%m-%d') if hasattr(exp, 'strftime') else (str(exp)[:10] if exp else ''),
                'targetObject': r[5] or '',
                'targetLocation': r[6] or '',
                'initialState': r[7] or '',
                'successCriteria': r[8] or '',
                'dataDuration': r[9],
                'avgEpisodeDuration': r[10],
                'collectProcess': r[11] or '',
                'collectorCount': r[12],
                'lighting': r[13] or '',
                'background': float(r[14]) if r[14] is not None else None,
                'ownerDepartment': r[15] or '',
            })
        return result

    def get_department_map(self):
        """t_department.departmentId -> departmentName（部门 GUID 到部门名称映射）。"""
        rows = db.session.execute(text(
            "SELECT departmentId, departmentName FROM t_department WHERE isDeleted = 0"
        )).fetchall()
        return {r[0]: r[1] or '' for r in rows if r[0]}
