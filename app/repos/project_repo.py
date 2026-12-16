# -*- coding: utf-8 -*-
"""项目列表（t_xiangmuliebiao）查询业务。

数据库会话复用 app.extensions.db，连接串来自 config.ini 的 [DATABASE]。
HTTP 入口见 app/views/other_view.py。
"""
from sqlalchemy import text

from app.extensions import db


class ProjectRepo:
    """t_xiangmuliebiao 项目列表查询。"""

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
