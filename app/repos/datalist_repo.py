# -*- coding: utf-8 -*-
"""数据列表（t_datalist）写入业务。

只负责数据库侧的插入逻辑，HTTP 入口见 app/views/other_view.py。
数据库会话复用 app.extensions.db，连接串来自 config.ini 的 [DATABASE]，
不需要在这里新建连接。
"""
import json
import logging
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

        # 文件类型码：mcap=1、hdf5=2、bag=3、lerobot=4、图片=5。
        # 未传/非法值留 NULL，兼容不关心该字段的旧调用方；数字字符串按数字入库。
        wenjianleixing = data.get("c_wenjianleixing")
        if isinstance(wenjianleixing, str) and wenjianleixing.strip().isdigit():
            wenjianleixing = int(wenjianleixing.strip())
        elif isinstance(wenjianleixing, bool) or not isinstance(wenjianleixing, int):
            wenjianleixing = None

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
            "c_wenjianleixing": wenjianleixing,
            "c_suoshuxiangmu": data.get("c_suoshuxiangmu"),
            "c_dangqianzhuangtai": data.get("c_dangqianzhuangtai", 1),
            "c_biaozhushuliang": data.get("c_biaozhushuliang"),
            # 文件大小/时长由其它程序提供，本链路一律留空，忽略外部传入
            "c_shujushichang": None,
            "c_wenjiandaxiao": None,
            "c_qingxizhuangtai": data.get("c_qingxizhuangtai", 1),
            "c_wenjianquanlujing": object_key,
            "c_wenjianshichang": None,
            "c_suoshushebei": data.get("c_suoshushebei"),
            "c_suoshurenwu": data.get("c_suoshurenwu"),
            "c_renwudongzuo": data.get("c_renwudongzuo"),
            "c_suolvetu": data.get("c_suolvetu"),
        }

        # 未显式给出 autoId 时不写入该列，让数据库自增，避免重复主键。
        if params["autoId"] is None:
            params.pop("autoId")
        return params

    def _resolve_location(self, data, params):
        """解析出 (bucket, objectKey)，供 Dispatcher 写进 jobParams。

        不新增 t_datalist 列，优先级：
          1) 请求体显式 c_bucket / c_objectkey
          2) c_wenjianquanlujing（项目里是 "bucket/object"）
          3) c_fileLocationMinio 里的预签名 URL（只解析，不下载）
        返回 (bucket, object_key)，解析不出则为 (None, None)。
        """
        bucket = data.get("c_bucket") or (params or {}).get("c_bucket")
        object_key = data.get("c_objectkey") or (params or {}).get("c_objectkey")
        if bucket and object_key:
            return bucket, object_key.lstrip("/")

        full = data.get("c_wenjianquanlujing") or params.get("c_wenjianquanlujing") or ""
        full = full or ""
        if "/" in full:
            b, _, key = full.lstrip("/").partition("/")
            if b and key:
                return b, key

        location = data.get("c_fileLocationMinio") or params.get("c_fileLocationMinio")
        if isinstance(location, dict):
            url = location.get("url")
        elif isinstance(location, list) and location:
            first = location[0]
            url = first.get("url") if isinstance(first, dict) else first
        elif isinstance(location, str):
            text_value = location.strip()
            if text_value[:1] in ("[", "{"):
                # 老数据把整个 [{"name","url"}] 塞在这个字段里，直接当 URL 用会被
                # urlparse 当成路径，解析出 "http:" 这种假桶名——先按 JSON 解开。
                try:
                    parsed = json.loads(text_value)
                except ValueError:
                    parsed = None
                if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
                    url = parsed[0].get("url")
                elif isinstance(parsed, dict):
                    url = parsed.get("url")
                else:
                    url = text_value
            else:
                url = text_value
        else:
            url = None
        if url:
            from app.utils.utils import parse_minio_url
            return parse_minio_url(url)
        return None, None

    def get_by_id(self, datalist_id):
        """按 datalistId 取一行（未删除），没有则返回 None。

        供「前端点按钮触发 convert」这类只需要位置信息的入口用；
        位置解析统一走 _resolve_location，避免和上传链路两套逻辑。
        """
        row = db.session.execute(text("""
            SELECT * FROM `lowcode_copy`.`t_datalist`
            WHERE datalistId = :datalistId AND isDeleted = 0
            LIMIT 1
        """), {"datalistId": datalist_id}).mappings().first()
        return dict(row) if row else None

    def resolve_location_by_id(self, datalist_id):
        """按 datalistId 查出 (bucket, objectKey, filename, row)，供建任务用。"""
        row = self.get_by_id(datalist_id)
        if not row:
            raise ValueError(f"未找到数据记录：{datalist_id}")
        bucket, object_key = self._resolve_location(row, row)
        return bucket, object_key, row.get("c_wenjianmingcheng"), row

    def get_names(self, datalist_ids):
        """批量取 datalistId -> 上传名称（c_wenjianmingcheng），导出记录里用来显示是哪些数据。"""
        ids = [str(i) for i in (datalist_ids or []) if i]
        if not ids:
            return {}
        in_ids = ",".join(":d%d" % n for n in range(len(ids)))
        rows = db.session.execute(text(f"""
            SELECT datalistId, c_wenjianmingcheng FROM `lowcode_copy`.`t_datalist`
            WHERE datalistId IN ({in_ids})
        """), {"d%d" % n: v for n, v in enumerate(ids)}).mappings().fetchall()
        return {r["datalistId"]: r["c_wenjianmingcheng"] for r in rows}

    def exists_by_dept_and_name(self, owner_department, filename):
        """检查同一部门下是否已有同名且未删除的文件（不区分项目）。

        条件：ownerDepartment + c_wenjianmingcheng + isDeleted = 0
        同一部门下不同项目的同名文件也算重复。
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

    def check_then_insert(self, data=None):
        """查重 + 插入合并：同部门同名(isDeleted=0)已存在则拒绝插入（不区分项目）。

        查重用的 ownerDepartment / c_wenjianmingcheng 取 _build_params 之后的值，
        保证与最终写入的值一致（含默认值回填）。
        返回 (code, datalistId, fullSql, exists)：
          -1001 表示重复、未插入；0 表示插入成功。
        """
        params = self._build_params(data)
        owner_department = params.get("ownerDepartment")
        filename = params.get("c_wenjianmingcheng")
        if self.exists_by_dept_and_name(owner_department, filename):
            return -1001, None, None, True

        try:
            self._execute_insert(params)
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        return 0, params["datalistId"], self.build_full_sql(params), False

    # 允许更新的列白名单（排除主键、筛选字段、isDeleted、createdOn）
    # 文件大小/时长（c_wenjiandaxiao、c_shujushichang、c_wenjianshichang）
    # 由其它程序提供，本链路不写，故移出白名单。
    UPDATABLE_FIELDS = (
        "c_fileLocationMinio", "c_fileLocation", "c_fileLocation2",
        "c_dangqianzhuangtai", "c_biaozhushuliang",
        "c_qingxizhuangtai", "c_wenjianquanlujing",
        "c_wenjianleixing",
        "c_suoshushebei", "c_suoshurenwu",
        "c_renwudongzuo", "c_suolvetu",
        "modifiedBy",
    )

    def _inject_download_url(self, updates):
        """按 c_wenjianquanlujing 生成 GET 预签名下载 URL，填入 c_fileLocationMinio。

        - c_wenjianquanlujing 形如 "桶/部门id/文件名"，解析出桶和 key 即可签名，
          因此前端只要传这一个字段即可，无需再自行生成签名。
        - 调用方已显式提供非空 c_fileLocationMinio 时跳过（幂等，不覆盖）。
        - 签名失败只记日志、不写该字段，不阻断主流程。
        返回生成的签名 URL（失败/跳过返回 None）。
        """
        full = (updates or {}).get("c_wenjianquanlujing")
        if not full:
            return None
        if updates.get("c_fileLocationMinio") not in (None, ""):
            return None
        try:
            from app.utils.minio_upload import presign_url
            bucket, object_key = self._resolve_location(
                {"c_wenjianquanlujing": full}, {})
            if not object_key:
                return None
            # 文件夹上传：c_wenjianquanlujing 是目录前缀（以 / 结尾），
            # 没有单一对象可签名下载，跳过，避免生成无效的 GET 链接。
            if object_key.endswith("/"):
                return None
            overrides = {"bucket": bucket} if bucket else None
            url = presign_url("GET", object_key, overrides=overrides)
            name = object_key.rsplit("/", 1)[-1] or "file"
            updates["c_fileLocationMinio"] = json.dumps(
                [{"name": name, "url": url}], ensure_ascii=False)
            return url
        except Exception as e:
            logging.warning("[presign] 生成下载链接失败: %s", e)
            return None

    def update_datalist_with_dispatch(self, data=None):
        """先提交 t_datalist 更新，再把建任务交给后台线程异步完成。

        上传流程是「先插记录（地址为空）→ 传完 MinIO → 调这里补地址」；
        地址写入和建任务拆成两步：
          1) 更新并在当前请求里提交，前端立刻看到地址，不再等建任务；
          2) 提交后由 dispatch_async 在后台线程建任务链并立即跑一轮。
        建任务失败不影响已提交的地址；调度器每个周期也会照常扫 t_shujujob，
        所以异步期间挂掉只丢这一轮加速，不会丢任务（幂等键保证不重复）。

        返回 (affected, datalistId, downloadUrl)，downloadUrl 为后端生成的下载签名
        （前端无需再自行调 presign）；jobs 由后台线程创建，需用 GET /other/jobs 查询。

        定位优先级：传了 datalistId 就按它精确定位（insert 返回值，推荐）；
        没传则回退 部门+项目+文件名 三元组，兼容旧调用方。
        """
        data = data or {}
        datalist_id = data.get("datalistId")
        owner_department = data.get("ownerDepartment")
        project = data.get("c_suoshuxiangmu")
        filename = data.get("c_wenjianmingcheng")
        filter_keys = ("ownerDepartment", "c_suoshuxiangmu", "c_wenjianmingcheng", "datalistId")
        updates = {k: v for k, v in data.items() if k not in filter_keys}
        # 下载签名改由后端生成：前端只传 c_wenjianquanlujing 即可
        download_url = self._inject_download_url(updates)

        try:
            if datalist_id:
                affected, datalist_id, row = self._update_by_id_and_row(datalist_id, updates)
            else:
                affected, datalist_id, row = self._update_and_id(
                    owner_department, project, filename, updates)
            if not datalist_id:
                raise ValueError(
                    f"未找到待更新的 t_datalist 记录：{datalist_id or (owner_department, project, filename)}")
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        bucket, object_key = self._resolve_location(data, row)
        # 文件夹模式（LeRobot 等，c_wenjianquanlujing 以 / 结尾）：
        # MinIO 没有目录对象，单文件预签名无法下载整个文件夹。
        # 后端流式把目录打包成与文件夹同级的 <部门id>/<文件夹名>.zip，
        # 再生成 MinIO 单文件预签名 GET URL 回填 c_fileLocationMinio，
        # 格式与单文件完全一致：[{"name":"xxx.zip","url":"http://.../uav/.../xxx.zip?X-Amz-..."}]，
        # 平台可直接识别并弹出下载；c_wenjianquanlujing 仍为目录前缀，不影响任务解析。
        if (object_key or '').endswith('/') and updates.get("c_fileLocationMinio") in (None, ""):
            folder_name = object_key.rstrip('/').rsplit('/', 1)[-1] or (filename or 'folder')
            zip_key = f"{object_key.rstrip('/')}.zip"
            try:
                from app.utils.minio_upload import pack_folder_to_minio, presign_url
                info = pack_folder_to_minio(
                    object_key, zip_key=zip_key, top_name=folder_name, bucket=bucket)
                get_url = presign_url('GET', info['zipKey'], bucket=info['bucket'])
                self.update_download_location_by_id(
                    datalist_id, get_url, f"{folder_name}.zip")
                download_url = get_url
                logging.info("[folder-zip] 打包并回填下载链接: %s/%s -> %s (%s bytes, %s files)",
                             info['bucket'], info['zipKey'], get_url, info['size'], info['files'])
            except Exception as exc:
                logging.warning("[folder-zip] 打包或回填 c_fileLocationMinio 失败: %s", exc)

        base_params = {
            "bucket": bucket,
            "objectKey": object_key,
            "deviceId": data.get("c_suoshushebei") or row.get("c_suoshushebei"),
            "userid": data.get("createdBy") or data.get("modifiedBy"),
        }
        self._dispatch_async(datalist_id, filename, base_params)
        return affected, datalist_id, download_url

    @staticmethod
    def _dispatch_async(datalist_id, filename, base_params):
        """把建任务丢到后台线程；没有 app（脚本/测试环境）时就地同步建。"""
        from flask import current_app

        try:
            app = current_app._get_current_object()
        except RuntimeError:
            app = None
        if app is None:
            from app.services.dispatcher import Dispatcher
            Dispatcher().dispatch(datalist_id=datalist_id, filename=filename,
                                  base_params=base_params, commit=True)
            return
        from app.schedule.job_scheduler import dispatch_async
        dispatch_async(app, datalist_id, filename, base_params,
                       created_by=base_params.get("userid"))

    def _update_and_id(self, owner_department, project, filename, updates):
        """先按条件查出那一行，再执行更新，返回 (affected, datalistId, row)。

        必须先查：更新里的 modifiedOn 是秒级字符串，和库里原有的微秒值比对，
        按 modifiedOn DESC 排序可能排错行；查出来的整行也顺带用来解析 bucket/objectKey。
        c_suoshuxiangmu 常为 NULL，用 <=> 做 NULL 安全比较，否则 `= NULL` 永远不命中。
        """
        row = db.session.execute(text("""
            SELECT * FROM `lowcode_copy`.`t_datalist`
            WHERE ownerDepartment <=> :ownerDepartment
              AND c_suoshuxiangmu <=> :c_suoshuxiangmu
              AND c_wenjianmingcheng = :c_wenjianmingcheng
              AND isDeleted = 0
            ORDER BY createdOn DESC
            LIMIT 1
        """), {
            "ownerDepartment": owner_department,
            "c_suoshuxiangmu": project,
            "c_wenjianmingcheng": filename,
        }).mappings().first()
        if not row:
            return 0, None, {}
        affected = self._update(owner_department, project, filename, updates)
        return affected, row["datalistId"], dict(row)

    def _update_by_id_and_row(self, datalist_id, updates):
        """按 datalistId 查出那一行再更新，返回 (affected, datalistId, row)。

        用 datalistId 精确定位，不受部门/项目/文件名变更影响；查出的整行
        同样用于解析 bucket/objectKey，口径与 _update_and_id 一致。
        """
        row = db.session.execute(text("""
            SELECT * FROM `lowcode_copy`.`t_datalist`
            WHERE datalistId = :datalistId AND isDeleted = 0
            LIMIT 1
        """), {"datalistId": datalist_id}).mappings().first()
        if not row:
            return 0, None, {}
        affected = self._update_by_datalist_id(datalist_id, updates)
        return affected, row["datalistId"], dict(row)

    def _update_by_datalist_id(self, datalist_id, updates):
        """仅按 datalistId 更新业务字段（isDeleted=0），返回受影响行数。"""
        fields = [f for f in self.UPDATABLE_FIELDS if f in (updates or {})]
        if not fields:
            return 0

        set_clause = ", ".join(f"`{f}` = :{f}" for f in fields) + ", `modifiedOn` = :modifiedOn"
        sql = text(f"""
            UPDATE `lowcode_copy`.`t_datalist`
            SET {set_clause}
            WHERE datalistId = :datalistId AND isDeleted = 0
        """)
        params = {}
        for f in fields:
            value = updates[f]
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            params[f] = value
        params["modifiedOn"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        params["datalistId"] = datalist_id

        result = db.session.execute(sql, params)
        return result.rowcount

    def update_download_location_by_id(self, datalist_id, download_url, name):
        """按 datalistId 回填 c_fileLocationMinio（文件夹 zip 的 MinIO 预签名 URL）。

        格式与单文件完全一致：[{"name": "<文件夹名>.zip", "url": "<MinIO 预签名 GET URL>"}]。
        """
        value = json.dumps([{"name": name, "url": download_url}], ensure_ascii=False)
        sql = text("""
            UPDATE `lowcode_copy`.`t_datalist`
            SET c_fileLocationMinio = :location, modifiedOn = :modifiedOn
            WHERE datalistId = :datalistId AND isDeleted = 0
        """)
        try:
            result = db.session.execute(sql, {
                "location": value,
                "modifiedOn": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "datalistId": datalist_id,
            })
            db.session.commit()
            return result.rowcount
        except Exception:
            db.session.rollback()
            raise

    def update_info_by_datalist_id(self, datalist_id, updates):
        """按 datalistId 回填 info 任务结果（缩略图、时长等），返回受影响行数。

        仅允许 c_suolvetu（[{"name","url"}] JSON 数组）、c_wenjiandaxiao（MB）、
        c_shujushichang（秒数）、c_wenjianshichang（可读时长字符串）；
        dict/list 自动序列化，自动刷新 modifiedOn。
        注意：大小/时长字段不在 UPDATABLE_FIELDS（上传接口白名单）里，这里单独放行。
        """
        allowed = ("c_suolvetu", "c_wenjiandaxiao", "c_shujushichang", "c_wenjianshichang")
        payload = {}
        for key, value in (updates or {}).items():
            if key in allowed and value is not None:
                payload[key] = json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value
        if not payload:
            return 0

        set_clause = ", ".join(f"`{f}` = :{f}" for f in payload) + ", `modifiedOn` = :modifiedOn"
        sql = text(f"""
            UPDATE `lowcode_copy`.`t_datalist`
            SET {set_clause}
            WHERE datalistId = :datalistId AND isDeleted = 0
        """)
        params = dict(payload)
        params["modifiedOn"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        params["datalistId"] = datalist_id
        try:
            result = db.session.execute(sql, params)
            db.session.commit()
            return result.rowcount
        except Exception:
            db.session.rollback()
            raise

    def update_by_dept_name_project(self, owner_department, project, filename, updates):
        """按 isDeleted=0 + 部门 + 项目 + 文件名 更新 t_datalist，返回受影响行数。

        updates: {列名: 新值}，仅 UPDATABLE_FIELDS 中的列生效；自动刷新 modifiedOn。
        """
        affected = self._update(owner_department, project, filename, updates)
        db.session.commit()
        return affected

    def _update(self, owner_department, project, filename, updates):
        fields = [f for f in self.UPDATABLE_FIELDS if f in (updates or {})]
        if not fields:
            return 0

        set_clause = ", ".join(f"`{f}` = :{f}" for f in fields) + ", `modifiedOn` = :modifiedOn"
        sql = text(f"""
            UPDATE `lowcode_copy`.`t_datalist`
            SET {set_clause}
            WHERE ownerDepartment <=> :ownerDepartment
              AND c_suoshuxiangmu <=> :c_suoshuxiangmu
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

        result = db.session.execute(sql, params)
        return result.rowcount

    def delete_by_datalist_id(self, datalist_id):
        """按 datalistId 逻辑删除 t_datalist 记录（isDeleted 置 1）。

        精确定位，不受部门/项目/文件名变化影响；只处理 isDeleted=0 的有效记录。
        返回受影响行数。
        """
        sql = text("""
            UPDATE `lowcode_copy`.`t_datalist`
            SET isDeleted = 1
            WHERE datalistId = :datalistId AND isDeleted = 0
        """)
        try:
            result = db.session.execute(sql, {"datalistId": datalist_id})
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
        """插入一条 t_datalist 记录，返回 (datalistId, 整句 SQL)。

        上传流程的第一步：此时文件还没到 MinIO，地址可为空；提交必须在这里完成，
        否则请求结束后事务被丢弃，后面的 /updatedatalist 找不到这一行。
        """
        params = self._build_params(data)
        try:
            self._execute_insert(params)
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        return params["datalistId"], self.build_full_sql(params)

    @staticmethod
    def db_target():
        """返回当前连接的数据库标识 host:port/db（不含账号密码），用于插入日志。

        直接取运行时的 SQLALCHEMY_DATABASE_URI，配置变更时日志自动跟随，
        避免硬编码导致的误导。取不到时返回占位符。
        """
        try:
            from flask import current_app
            uri = current_app.config.get('SQLALCHEMY_DATABASE_URI', '')
            # 形如 mysql+pymysql://root:root@10.89.33.94:4001/lowcode_copy
            loc = uri.rsplit('@', 1)[1] if '@' in uri else uri
            return loc.split('?', 1)[0] or '(unknown db)'
        except Exception:
            return '(unknown db)'

    @staticmethod
    def _execute_insert(params):
        columns = list(params.keys())
        col_sql = ", ".join(f"`{c}`" for c in columns)
        val_sql = ", ".join(f":{c}" for c in columns)
        sql = text(
            f"INSERT INTO `lowcode_copy`.`t_datalist` ({col_sql}) VALUES ({val_sql})"
        )
        db.session.execute(sql, params)

    def insert_datalist_with_dispatch(self, data=None, payload=None):
        """插入 t_datalist 并按文件类型建出处理任务链（同一事务）。

        返回 (datalistId, jobs, 整句 SQL)，jobs 为 [{"jobId","jobType","dependsOn"}]。
        任何一步失败整体回滚，不会留下「有文件没任务」的记录。
        """
        from app.services.dispatcher import Dispatcher

        data = data or {}
        params = self._build_params(data)
        bucket, object_key = self._resolve_location(data, params)
        owner = data.get("createdBy") or params.get("createdBy")

        try:
            self._execute_insert(params)
            jobs = Dispatcher().dispatch(
                datalist_id=params["datalistId"],
                filename=params["c_wenjianmingcheng"],
                base_params={
                    "bucket": bucket,
                    "objectKey": object_key,
                    "deviceId": data.get("c_suoshushebei"),
                    "userid": owner,
                },
                payload=payload or data,
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        return params["datalistId"], jobs, self.build_full_sql(params)
