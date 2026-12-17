# -*- coding: utf-8 -*-
"""数据列表（t_datalist）写入业务。

只负责数据库侧的插入逻辑，HTTP 入口见 app/views/other_view.py。
数据库会话复用 app.extensions.db，连接串来自 config.ini 的 [DATABASE]，
不需要在这里新建连接。
"""
import json
import uuid
from datetime import datetime

from sqlalchemy import text

from app.extensions import db


# 以下默认值取自需求中给出的 INSERT 语句，空参数调用时插入的记录与示例一致。
DEFAULT_OWNER = "0000021-00000000000000000000000000000001"
# createdOn / modifiedOn 默认取当前时间，不再沿用示例 SQL 的固定时间
DEFAULT_FILENAME = "20250717_DualPiper_Pen_02.mcap"
DEFAULT_MINIO_URL = (
    "http://10.89.34.9:4002/uav/uploads/test/20250717_DualPiper_Pen_02.mcap"
    "?X-Amz-Algorithm=AWS4-HMAC-SHA256"
    "&X-Amz-Credential=minioadmin%2F20260428%2Fus-east-1%2Fs3%2Faws4_request"
    "&X-Amz-Date=20260428T010040Z&X-Amz-Expires=3600"
    "&X-Amz-SignedHeaders=host"
    "&X-Amz-Signature=cc9b456fb488d774cdc07999a986d28dd3fbd35b0852e70710df9f2ff8b49bc8"
)


class DataListRepo:
    """t_datalist 数据列表写入。"""

    def _build_params(self, data):
        """合并外部传入字段与示例默认值，返回完整的 SQL 参数 dict。"""
        data = data or {}

        filename = data.get("c_wenjianmingcheng") or DEFAULT_FILENAME
        # 显式传入（含空字符串）时原样使用，未传才回退示例默认路径。
        # 预插入阶段前端传 "" 表示"路径待上传成功后填入"，不能被 or 回退成假路径。
        object_key = (
            data["c_wenjianquanlujing"]
            if "c_wenjianquanlujing" in data
            else f"uav/uploads/test/{filename}"
        )
        owner = data.get("createdBy") or DEFAULT_OWNER

        # c_fileLocationMinio 支持四种写法：
        #   1) 不传            -> 使用示例中的预签名 URL（按示例包成单元素数组）
        #   2) 传空字符串 ""    -> 原样保留为空字符串（预插入阶段，等待上传成功后 update）
        #   3) 传非空字符串     -> 视为文件 URL，包成 [{"name":..,"url":..}]
        #   4) 传 list / dict  -> 直接序列化成需求里的 JSON 字符串
        minio_location = data.get("c_fileLocationMinio")
        if minio_location is None:
            minio_location = [{"name": filename, "url": DEFAULT_MINIO_URL}]
        elif isinstance(minio_location, str):
            if minio_location != "":
                minio_location = [{"name": filename, "url": minio_location}]
        if isinstance(minio_location, (list, dict)):
            minio_location = json.dumps(minio_location, ensure_ascii=False)

        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        params = {
            "autoId": data.get("autoId"),  # None 时交给数据库自增
            "datalistId": data.get("datalistId") or f"0001003-{uuid.uuid4().hex}",
            "createdOn": data.get("createdOn") or now,
            "createdBy": owner,
            "ownerUser": data.get("ownerUser") or owner,
            "ownerDepartment": data.get("ownerDepartment") or owner,
            "modifiedOn": data.get("modifiedOn") or now,
            "modifiedBy": data.get("modifiedBy") or owner,
            "isDeleted": data.get("isDeleted", 0),
            "c_fileLocationMinio": minio_location,
            "c_fileLocation": data.get("c_fileLocation"),
            "c_fileLocation2": data.get("c_fileLocation2"),
            "c_wenjianmingcheng": filename,
            "c_suoshuxiangmu": data.get("c_suoshuxiangmu"),
            "c_dangqianzhuangtai": data.get("c_dangqianzhuangtai", 1),
            "c_biaozhushuliang": data.get("c_biaozhushuliang"),
            "c_shujushichang": data.get("c_shujushichang", 0),
            "c_wenjiandaxiao": data.get("c_wenjiandaxiao", 89.8),
            "c_qingxizhuangtai": data.get("c_qingxizhuangtai", 1),
            "c_wenjianquanlujing": object_key,
            "c_wenjianshichang": data.get("c_wenjianshichang") or "",
            "c_suoshushebei": data.get("c_suoshushebei"),
            "c_suoshurenwu": data.get("c_suoshurenwu"),
            "c_renwudongzuo": data.get("c_renwudongzuo"),
            "c_suoshuceshirenwu": data.get("c_suoshuceshirenwu"),
            "c_suolvetu": data.get("c_suolvetu"),
        }

        # 未显式给出 autoId 时不写入该列，让数据库自增，避免重复主键。
        if params["autoId"] is None:
            params.pop("autoId")
        return params

    def exists_by_dept_and_name(self, owner_department, filename):
        """检查同一部门下是否已有同名且未删除的文件。

        条件：ownerDepartment + c_wenjianmingcheng + isDeleted = 0
        """
        sql = text("""
            SELECT 1 FROM `lowcode_copy`.`t_datalist`
            WHERE ownerDepartment = :ownerDepartment
              AND c_wenjianmingcheng = :c_wenjianmingcheng
              AND isDeleted = 0
            LIMIT 1
        """)
        row = db.session.execute(sql, {
            "ownerDepartment": owner_department,
            "c_wenjianmingcheng": filename,
        }).first()
        return row is not None

    # 允许更新的列白名单（排除主键、筛选字段、isDeleted、createdOn）
    UPDATABLE_FIELDS = (
        "c_fileLocationMinio", "c_fileLocation", "c_fileLocation2",
        "c_dangqianzhuangtai", "c_biaozhushuliang", "c_shujushichang",
        "c_wenjiandaxiao", "c_qingxizhuangtai", "c_wenjianquanlujing",
        "c_wenjianshichang", "c_suoshushebei", "c_suoshurenwu",
        "c_renwudongzuo", "c_suoshuceshirenwu", "c_suolvetu",
        "modifiedBy",
    )

    def update_by_dept_name_project(self, owner_department, project, filename, updates):
        """按 isDeleted=0 + 部门 + 项目 + 文件名 更新 t_datalist，返回受影响行数。

        updates: {列名: 新值}，仅 UPDATABLE_FIELDS 中的列生效；自动刷新 modifiedOn。
        """
        fields = [f for f in self.UPDATABLE_FIELDS if f in (updates or {})]
        if not fields:
            return 0

        set_clause = ", ".join(f"`{f}` = :{f}" for f in fields) + ", `modifiedOn` = :modifiedOn"
        sql = text(f"""
            UPDATE `lowcode_copy`.`t_datalist`
            SET {set_clause}
            WHERE ownerDepartment = :ownerDepartment
              AND c_suoshuxiangmu = :c_suoshuxiangmu
              AND c_wenjianmingcheng = :c_wenjianmingcheng
              AND isDeleted = 0
        """)
        # 与 _build_params（insert）保持一致：dict/list 列（如 c_fileLocationMinio 的
        # [{name,url}] 数组）必须先 JSON 序列化成字符串，否则 SQLAlchemy 报
        # "dict can not be used as parameter"。传字符串则原样保留（兼容前端已 JSON.stringify 的写法）。
        params = {}
        for f in fields:
            value = updates[f]
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            params[f] = value
        params["modifiedOn"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        params["ownerDepartment"] = owner_department
        params["c_suoshuxiangmu"] = project
        params["c_wenjianmingcheng"] = filename

        try:
            result = db.session.execute(sql, params)
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        return result.rowcount

    def delete_by_dept_name_project(self, owner_department, filename, project):
        """按 部门 + 文件名 + 项目 逻辑删除 t_datalist 记录（isDeleted 置 1）。

        只处理 isDeleted=0 的有效记录，返回受影响行数。
        """
        sql = text("""
            UPDATE `lowcode_copy`.`t_datalist`
            SET isDeleted = 1
            WHERE ownerDepartment = :ownerDepartment
              AND c_wenjianmingcheng = :c_wenjianmingcheng
              AND c_suoshuxiangmu = :c_suoshuxiangmu
              AND isDeleted = 0
        """)
        params = {
            "ownerDepartment": owner_department,
            "c_wenjianmingcheng": filename,
            "c_suoshuxiangmu": project,
        }
        try:
            result = db.session.execute(sql, params)
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        return result.rowcount

    @staticmethod
    def _format_sql_value(value):
        """把参数值渲染成可直接执行的 SQL 字面量，仅用于日志展示。"""
        if value is None:
            return "NULL"
        if isinstance(value, bool):
            return "1" if value else "0"
        if isinstance(value, (int, float)):
            return str(value)
        escaped = str(value).replace("\\", "\\\\").replace("'", "\\'")
        return f"'{escaped}'"

    def build_full_sql(self, params):
        """根据参数生成整句 INSERT SQL（带具体值），用于打印日志。"""
        columns = list(params.keys())
        col_sql = ", ".join(f"`{c}`" for c in columns)
        val_sql = ", ".join(self._format_sql_value(params[c]) for c in columns)
        return f"INSERT INTO `lowcode_copy`.`t_datalist` ({col_sql}) VALUES ({val_sql});"

    def insert_datalist(self, data=None):
        """插入一条 t_datalist 记录，返回 (datalistId, 整句 SQL)。"""
        params = self._build_params(data)
        columns = list(params.keys())
        col_sql = ", ".join(f"`{c}`" for c in columns)
        val_sql = ", ".join(f":{c}" for c in columns)
        sql = text(
            f"INSERT INTO `lowcode_copy`.`t_datalist` ({col_sql}) VALUES ({val_sql})"
        )

        try:
            db.session.execute(sql, params)
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        return params["datalistId"], self.build_full_sql(params)
