# -*- coding: utf-8 -*-
"""统一任务表 t_shujujob 的读写。

调度器只通过这里操作任务状态；业务 Job 不直接碰 t_shujujob。
所有方法默认使用当前 db.session，调用方可自行决定 commit 时机：
  - Dispatcher.enqueue_chain 只在内存里 add，不提交（与 t_datalist 插入同事务）
  - 调度器每步单独 commit（claim / succeed / fail 各自落库）
"""
import hashlib
import json
import logging
import uuid
from datetime import datetime, timedelta
from typing import Iterable, Optional

from sqlalchemy import text

from app.constants import JobStatus, JobType, TaskType
from app.extensions import db
from app.models import DataJob

logger = logging.getLogger(__name__)


def new_job_id() -> str:
    return f"0001018-{uuid.uuid4().hex}"


def make_job_id(*parts) -> str:
    """按「内容维度 + 批次」生成 jobId：同样的输入+同一批次永远得到同一个 id。

    parts 里必须带上批次号/时间戳，否则同一数据每次导出会算出同一个 id。
    去重仍然靠这个 id（uk_jobId 唯一键），不需要 uk_dedupe：
      normalize / info -> (datalistId, batchId)
      convert          -> (datalistId, kind, batchId)
    """
    raw = "|".join(str(p) for p in parts)
    return "0001018-" + hashlib.md5(raw.encode("utf-8")).hexdigest()


def _as_dict(row) -> dict:
    """把 execute(...).mappings() 的行整理成 dict，并把 jobParams 反序列化。"""
    data = dict(row)
    params = data.get("jobParams")
    if isinstance(params, (str, bytes)):
        try:
            data["jobParams"] = json.loads(params)
        except Exception:
            data["jobParams"] = {}
    return data


def _load_params(value) -> dict:
    """jobParams（MySQL 驱动可能已解析成 dict，也可能给 str/bytes）-> dict。"""
    if isinstance(value, (str, bytes)):
        try:
            return json.loads(value) or {}
        except Exception:
            return {}
    return value or {}


def _fmt_time(value) -> Optional[str]:
    """datetime -> "YYYY-MM-DD HH:MM:SS"；字符串/None 原样返回。

    Flask 默认把 datetime 序列化成 RFC 822（"Mon, 21 Dec 2026 15:19:37 GMT"），
    前端按 ISO 字符串解析只会读出前半截，必须在这里定型。
    """
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return value


class JobRepo:
    # ------------------------------------------------------------ 写入（分派时用）
    def enqueue(
        self,
        md_datalist_id: str,
        job_type: str,
        job_params: Optional[dict] = None,
        depends_on: Optional[str] = None,
        max_retry: int = 3,
        created_by: Optional[str] = None,
        job_kind: str = "",
        dedupe_key: Optional[tuple] = None,
        commit: bool = False,
        supersede: bool = True,
    ) -> str:
        """新建一条待处理任务，返回 jobId。

        每次导出都是一次新建，不复用旧任务。jobId 由 dedupe_key 算 md5，
        而 dedupe_key 里必须带本次的批次号（batchId），所以同一个数据每次
        导出都会得到一个新 id。

        supersede=True 时，会把同一数据、同一类型、同一 jobKind 下还没结束
        的旧任务标记删除（isDeleted=1）——那些是上一次导出留下、还没跑完的
        残留，留着只会在导出记录里和新的这条混在一起，还白白占着并发名额。
        已经跑完的旧任务（成功/失败）一律保留：它对应一份真实产物或一条真实
        报错，是用户的历史记录。旧产物仍在 MinIO，不会被删。
        """
        if dedupe_key is None:
            dedupe_key = (md_datalist_id, job_type, job_kind,
                          (job_params or {}).get("batchId"))
        job_id = make_job_id(*dedupe_key)

        if supersede and job_type in (JobType.BATCH, JobType.NORMALIZE, JobType.INFO):
            self._supersede(md_datalist_id, job_type, job_kind, except_id=job_id)

        params = dict(job_params or {})
        if job_kind:
            params.setdefault("jobKind", job_kind)

        now = datetime.now()
        job = DataJob(
            jobId=job_id,
            mdDatalistId=md_datalist_id,
            jobType=job_type,
            jobParams=params,
            dependsOn=depends_on,
            status=int(JobStatus.PENDING),
            retryCount=0,
            maxRetry=max_retry,
            leaseUntil=None,
            errorMessage=None,
            createdOn=now,
            createdBy=created_by,
            modifiedOn=now,
            modifiedBy=created_by,
            isDeleted=0,
        )
        db.session.add(job)
        if commit:
            try:
                db.session.commit()
            except Exception:
                # 极小概率：两次导出撞到同一批次号 + 同一数据。回滚后当幂等处理。
                db.session.rollback()
                if self.get(job_id):
                    return job_id
                raise
        return job.jobId

    def _supersede(self, md_datalist_id: str, job_type: str, job_kind: str,
                   except_id: str) -> int:
        """把同一数据、同一类型、同一变体下「还没结束」的旧任务标记删除。

        成功的旧任务保留（它对应一份真实产物，可能已经被单独下载过；
        每次导出都是新记录，会在列表里按时间排在新记录后面，由
        _source_versions 保证「当前版本」认的是最新那条）。只删待处理/
        处理中的：它们要么是上一轮没跑完的残留，要么即将跑出一个没人要的产物。
        """
        sql = """
            UPDATE `t_shujujob`
            SET isDeleted = 1, modifiedOn = NOW()
            WHERE mdDatalistId = :datalistId AND jobType = :jobType
              AND isDeleted = 0 AND status IN (:pending, :processing)
              AND jobId <> :exceptId
        """
        base = {"datalistId": md_datalist_id, "jobType": job_type,
                "pending": int(JobStatus.PENDING),
                "processing": int(JobStatus.PROCESSING),
                "exceptId": except_id}
        if job_kind:
            sql += " AND JSON_UNQUOTE(JSON_EXTRACT(jobParams, '$.jobKind')) = :jobKind"
            base["jobKind"] = job_kind
        res = db.session.execute(text(sql), base)
        if res.rowcount:
            logger.info(f"数据 {md_datalist_id} 的旧 {job_type}/{job_kind} "
                        f"未结束任务已标记删除：{res.rowcount} 条")
        return res.rowcount or 0

    def enqueue_chain(
        self,
        md_datalist_id: str,
        steps: Iterable[dict],
        base_params: Optional[dict] = None,
        created_by: Optional[str] = None,
        commit: bool = False,
    ) -> list[dict]:
        """按顺序写入一条任务链，后一条 dependsOn 前一条。

        steps: [{"jobType": "normalize", "jobKind": "", "params": {...}, "maxRetry": 3}, ...]
        返回 [{"jobId","jobType","jobKind","dependsOn"}]，与传入顺序一致。
        链上的任务都按本次批次（base_params.batchId）算 jobId，每次上传/导出
        都是一条全新的链。
        """
        base = dict(base_params or {})
        previous: Optional[str] = None
        result = []
        for step in steps:
            params = {**base, **(step.get("params") or {})}
            job_kind = step.get("jobKind") or ""
            job_id = self.enqueue(
                md_datalist_id=md_datalist_id,
                job_type=step["jobType"],
                job_params=params,
                depends_on=previous,
                max_retry=int(step.get("maxRetry", 3)),
                created_by=created_by,
                job_kind=job_kind,
            )
            result.append({
                "jobId": job_id,
                "jobType": step["jobType"],
                "jobKind": job_kind,
                "dependsOn": previous,
            })
            previous = job_id
        if commit:
            db.session.commit()
        return result

    # ------------------------------------------------------------ 认领 / 心跳
    def claim(self, job_type: str, limit: int, lease_seconds: int,
              worker_id: str = "scheduler") -> list[dict]:
        """原子认领若干可执行任务：status=1 且前置任务已成功。

        MySQL 的 UPDATE ... ORDER BY ... LIMIT 是单语句原子的；
        配合 leaseUntil 可防多实例重复消费（跨进程），进程内由调度器加锁。
        """
        if limit <= 0:
            return []
        # 认领标记用「本次认领的唯一租约到期时间」做等值匹配：
        # worker_id 里带进程+自增序号，leaseUntil 精确到微秒，双重避免误取别人的任务。
        token = f"{worker_id}#{uuid.uuid4().hex[:12]}"
        # 只认「单条前置任务已成功」：上传链路是 normalize -> info -> quality 的链，
        # 后一条的 dependsOn 就是前一条。批量导出是单条 batch 任务，没有前置。
        depends_clause = """
            AND (
              dependsOn IS NULL OR EXISTS (
                SELECT 1 FROM (SELECT jobId, status, isDeleted FROM `t_shujujob`) p
                WHERE p.jobId = dependsOn AND p.status = :success AND p.isDeleted = 0)
            )
        """
        sql = text(f"""
            UPDATE `t_shujujob` j
            JOIN (
                SELECT jobId FROM `t_shujujob`
                WHERE status = :pending AND jobType = :jobType AND isDeleted = 0
                  {depends_clause}
                ORDER BY createdOn
                LIMIT :limit
            ) cand ON cand.jobId = j.jobId
            SET j.status = :processing,
                j.leaseUntil = DATE_ADD(NOW(), INTERVAL :lease SECOND),
                j.modifiedOn = NOW(),
                j.modifiedBy = :worker
        """)
        db.session.execute(sql, {
            "processing": int(JobStatus.PROCESSING),
            "pending": int(JobStatus.PENDING),
            "success": int(JobStatus.SUCCESS),
            "jobType": job_type,
            "lease": int(lease_seconds),
            "worker": token,
            "limit": int(limit),
        })
        db.session.commit()

        rows = db.session.execute(text("""
            SELECT jobId FROM `t_shujujob`
            WHERE status = :processing AND jobType = :jobType
              AND modifiedBy = :worker AND isDeleted = 0
            ORDER BY createdOn
        """), {
            "processing": int(JobStatus.PROCESSING),
            "jobType": job_type,
            "worker": token,
        }).fetchall()
        ids = [r[0] for r in rows]
        return self.get_many(ids)

    def heartbeat(self, job_id: str, lease_seconds: int) -> None:
        # 注意：不要改 modifiedBy，claim 用它做认领标记
        db.session.execute(text("""
            UPDATE `t_shujujob`
            SET leaseUntil = DATE_ADD(NOW(), INTERVAL :lease SECOND)
            WHERE jobId = :jobId AND status = :processing
        """), {"lease": int(lease_seconds), "jobId": job_id,
                "processing": int(JobStatus.PROCESSING)})
        db.session.commit()

    def reclaim_expired(self) -> int:
        """把租约到期的处理中任务放回待处理（worker 掉线/进程被杀）。"""
        res = db.session.execute(text("""
            UPDATE `t_shujujob`
            SET status = :pending, leaseUntil = NULL, modifiedOn = NOW()
            WHERE status = :processing AND leaseUntil IS NOT NULL AND leaseUntil < NOW()
              AND isDeleted = 0
        """), {"pending": int(JobStatus.PENDING),
                "processing": int(JobStatus.PROCESSING)})
        db.session.commit()
        return res.rowcount or 0

    # ------------------------------------------------------------ 结束
    def succeed(self, job_id: str, result: Optional[dict] = None) -> Optional[str]:
        """标记成功。result.mcapObjectKey 会回填到后续任务的 jobParams。

        返回下一个依赖本任务的 jobId（若有），方便调度器马上触发下一环。
        """
        job = self.get(job_id)
        if job is None:
            return None
        # 重读这一行：同一会话里可能还留着旧快照（例如 requeue 刚写进去的新
        # batchId），用旧快照会把它覆盖回去。
        fresh = self.get(job_id) or job
        params = dict(fresh.get("jobParams") or {})
        # 重跑同一 jobId 时不能把上一次的产物带进去：失败会被误当成有产物，
        # 批次里也会混进上次的 artifactObjectKey。
        params.pop("artifactObjectKey", None)
        if result:
            # convert 的产物单独存 artifactObjectKey，不覆盖 objectKey（那是源文件位置，
            # 重跑/重新分派还要用它）
            for key, value in result.items():
                if key == "objectKey":
                    params["artifactObjectKey"] = value
                else:
                    params[key] = value

        db.session.execute(text("""
            UPDATE `t_shujujob`
            SET status = :success, leaseUntil = NULL, modifiedOn = NOW(),
                jobParams = :jobParams, errorMessage = NULL
            WHERE jobId = :jobId
        """), {
            "success": int(JobStatus.SUCCESS),
            "jobParams": json.dumps(params, ensure_ascii=False),
            "jobId": job_id,
        })

        # 把 normalize 的产物 key 同步给后续任务
        next_rows = db.session.execute(text("""
            SELECT jobId FROM `t_shujujob`
            WHERE dependsOn = :jobId AND status = :pending AND isDeleted = 0
        """), {"jobId": job_id, "pending": int(JobStatus.PENDING)}).fetchall()
        for (next_id,) in next_rows:
            next_job = self.get(next_id)
            next_params = dict((next_job or {}).get("jobParams") or {})
            if result and "mcapObjectKey" in result:
                next_params["mcapObjectKey"] = result["mcapObjectKey"]
            elif result and "objectKey" in result:
                # convert / merge 的产物就是下游要读的文件；convert 没有下游，
                # 这里的 objectKey 不会被当成源文件位置覆盖
                next_params["sourceObjectKey"] = result["objectKey"]
            db.session.execute(text("""
                UPDATE `t_shujujob` SET jobParams = :jobParams WHERE jobId = :jobId
            """), {
                "jobParams": json.dumps(next_params, ensure_ascii=False),
                "jobId": next_id,
            })
        db.session.commit()
        return next_rows[0][0] if next_rows else None

    def fail(self, job_id: str, error: str, retryable: bool = True) -> None:
        """标记失败。可重试且未超限则回到待处理；否则置 4 并级联终止后续任务。"""
        job = self.get(job_id)
        if job is None:
            return
        retry_count = int(job.get("retryCount") or 0)
        max_retry = int(job.get("maxRetry") or 0)
        can_retry = retryable and retry_count < max_retry

        if can_retry:
            db.session.execute(text("""
                UPDATE `t_shujujob`
                SET status = :pending, retryCount = :retryCount, leaseUntil = NULL,
                    errorMessage = :error, modifiedOn = NOW()
                WHERE jobId = :jobId
            """), {
                "pending": int(JobStatus.PENDING),
                "retryCount": retry_count + 1,
                "error": error,
                "jobId": job_id,
            })
        else:
            db.session.execute(text("""
                UPDATE `t_shujujob`
                SET status = :failed, leaseUntil = NULL,
                    errorMessage = :error, modifiedOn = NOW()
                WHERE jobId = :jobId
            """), {
                "failed": int(JobStatus.FAILED),
                "error": error,
                "jobId": job_id,
            })
            self._cascade_fail(job_id, f"前置任务失败：{job_id}")
        db.session.commit()

    def _cascade_fail(self, job_id: str, reason: str) -> None:
        """把依赖已失败任务的后续任务一并置失败，避免永远卡在待处理。"""
        db.session.execute(text("""
            UPDATE `t_shujujob`
            SET status = :failed, errorMessage = :reason, modifiedOn = NOW()
            WHERE dependsOn = :jobId AND status = :pending AND isDeleted = 0
        """), {
            "failed": int(JobStatus.FAILED),
            "pending": int(JobStatus.PENDING),
            "reason": reason,
            "jobId": job_id,
        })

    # ------------------------------------------------------------ 查询
    def get(self, job_id: str) -> Optional[dict]:
        row = db.session.execute(text("""
            SELECT jobId, mdDatalistId, jobType, jobParams, dependsOn, status,
                   retryCount, maxRetry, leaseUntil, errorMessage,
                   createdOn, createdBy, modifiedOn, modifiedBy
            FROM `t_shujujob` WHERE jobId = :jobId AND isDeleted = 0
        """), {"jobId": job_id}).mappings().first()
        return _as_dict(row) if row else None

    def get_many(self, job_ids: list[str]) -> list[dict]:
        if not job_ids:
            return []
        rows = db.session.execute(text("""
            SELECT jobId, mdDatalistId, jobType, jobParams, dependsOn, status,
                   retryCount, maxRetry, leaseUntil, errorMessage,
                   createdOn, createdBy, modifiedOn, modifiedBy
            FROM `t_shujujob`
            WHERE jobId IN :ids AND isDeleted = 0
        """), {"ids": tuple(job_ids)}).mappings().fetchall()
        by_id = {r["jobId"]: _as_dict(r) for r in rows}
        return [by_id[i] for i in job_ids if i in by_id]

    def list_by_datalist(self, datalist_id: str) -> list[dict]:
        """某个数据的全部任务（前端列表/详情用）。

        成功的 convert / merge 额外带一个现签的下载链接：产物 URL 是任务成功时签发、
        7 天过期，写死在 jobParams 里迟早失效，所以每次查询都按 objectKey 重签。
        重签失败（MinIO 不可达等）不影响任务列表本身，链接留空。
        """
        rows = db.session.execute(text("""
            SELECT jobId, jobType, dependsOn, status, retryCount, maxRetry,
                   errorMessage, createdOn, modifiedOn, jobParams
            FROM `t_shujujob`
            WHERE mdDatalistId = :datalistId AND isDeleted = 0
            ORDER BY createdOn
        """), {"datalistId": datalist_id}).mappings().fetchall()
        result = []
        for r in rows:
            item = dict(r)
            params = _load_params(item.pop("jobParams", None))
            # 导出按 jobKind 区分（lerobot / hdf5），前端据此展示格式
            item["jobKind"] = params.get("jobKind") or ""
            item["taskType"] = params.get("taskType")
            # 产物所在的桶
            item["bucket"] = params.get("bucket")
            if item.get("jobType") == JobType.BATCH:
                # 一次导出多个数据：完整清单在 batchItems
                item["sourceIds"] = [s.get("datalistId")
                                     for s in params.get("batchItems") or []]
            artifact = self._artifact(item, params)
            if artifact:
                item["artifact"] = artifact
            result.append(item)
        return result

    def _artifact(self, job: dict, params: dict) -> Optional[dict]:
        """已完成任务的可下载产物：{"objectKey","url"}；没有产物返回 None。"""
        if int(job.get("status") or 0) != int(JobStatus.SUCCESS):
            return None
        if job.get("jobType") != JobType.BATCH:
            return None
        object_key = params.get("artifactObjectKey")
        bucket = params.get("bucket")
        if not object_key or not bucket:
            return None
        try:
            from app.services.jobs.normalize_job import _presigned_url

            return {"objectKey": object_key, "url": _presigned_url(bucket, object_key)}
        except Exception:
            return {"objectKey": object_key, "url": None}

    # ------------------------------------------------------------ 批次（每次导出/上传一个 batchId）
    def count_batch_by_status(self, batch_id: str, status, job_type: str = JobType.BATCH) -> int:
        row = db.session.execute(text("""
            SELECT COUNT(1) FROM `t_shujujob`
            WHERE jobType = :jobType AND isDeleted = 0 AND status = :status
              AND JSON_UNQUOTE(JSON_EXTRACT(jobParams, '$.batchId')) = :batchId
        """), {"jobType": job_type, "batchId": batch_id,
                "status": int(status)}).first()
        return int(row[0]) if row else 0

    # ------------------------------------------------------------ 导出记录（batch 的产物）
    def list_exports(self, datalist_ids: list[str]) -> list[dict]:
        """查询与这组数据「相关」的导出记录，按创建时间倒序。

        相关 = 命中下面任一条：
          - batch 任务的 mdDatalistId 在这些 id 里
          - batch 任务的 jobParams.batchItems 里引用了其中任一 id
        """
        ids = [str(i) for i in (datalist_ids or []) if i]
        if not ids:
            return []
        in_ids = ",".join(":d%d" % n for n in range(len(ids)))
        # 用 JSON_CONTAINS 判断 batchItems 数组里有没有 datalistId 等于给定值
        contains = " OR ".join(
            "JSON_CONTAINS(COALESCE(jobParams, '[]'), "
            "JSON_OBJECT('datalistId', :d%d), '$.batchItems')" % n
            for n in range(len(ids))
        )
        params = {"d%d" % n: v for n, v in enumerate(ids)}
        rows = db.session.execute(text(f"""
            SELECT jobId, mdDatalistId, jobType, jobParams, status, errorMessage,
                   createdOn, modifiedOn
            FROM `t_shujujob`
            WHERE jobType = :batch
              AND isDeleted = 0
              AND (mdDatalistId IN ({in_ids}) OR ({contains}))
            ORDER BY createdOn DESC
            LIMIT 200
        """), {**params, "batch": JobType.BATCH}
        ).mappings().fetchall()

        result = []
        for r in rows:
            item = _as_dict(r)
            params_ = _load_params(item.pop("jobParams", None))
            item["jobKind"] = params_.get("jobKind") or ""
            item["taskType"] = params_.get("taskType")
            # 一次导出多个数据：完整清单在 batchItems（mdDatalistId 只是第一个）
            item["sourceIds"] = [s.get("datalistId")
                                 for s in params_.get("batchItems") or []] \
                or [item["mdDatalistId"]]
            # 各源的上传名称：记录里只存了 id，显示还得看 t_datalist
            names = self._names(item["sourceIds"])
            item["sourceNames"] = [names.get(i) or i for i in item["sourceIds"]]
            item["artifact"] = self._artifact(item, params_)
            # 每个源「现在」的产物版本：和记录里当时的产物
            # （jobParams.sourceObjectKeys，单数据也写）一比，
            # 值不同 = 数据后来重新导出过，这条结果已过期
            used_all = params_.get("sourceObjectKeys") or {}
            if not isinstance(used_all, dict):
                used_all = {}
            now = self._source_versions(
                item["sourceIds"],
                item.get("taskType") or TaskType.LEROBOT)
            versions = {}
            for i in item["sourceIds"]:
                current = now.get(i)
                # 单数据导出：记录自己的产物就是该数据当时的产物
                # （jobParams.sourceObjectKeys 没写时兜底，兼容早期记录）
                used = used_all.get(i)
                if not used and item["mdDatalistId"] == i:
                    used = (item["artifact"] or {}).get("objectKey")
                versions[i] = {"used": used, "current": current,
                               "stale": bool(used and current and used != current)}
            item["sourceVersions"] = versions
            # 时间统一成 "YYYY-MM-DD HH:MM:SS"：datetime 直接丢给 Flask 会序列化成
            # RFC 822（"Mon, 21 Dec 2026 15:19:37 GMT"），前端按 ISO 解析会错位
            item["createdOn"] = _fmt_time(item.get("createdOn"))
            item["modifiedOn"] = _fmt_time(item.get("modifiedOn"))
            result.append(item)
        return result

    def _source_versions(self, datalist_ids: list[str],
                         task_type: int = None) -> dict[str, Optional[str]]:
        """datalistId -> 它最新那次成功导出的产物 objectKey。

        两处要看：单数据导出的产物在 jobParams.artifactObjectKey，
        多数据导出（合并结果）在各源的 jobParams.batchArtifacts[id]。
        task_type 不传时只看 LeRobot。

        返回 {"id": "xxx-lerobot-时间戳.tar.gz"} 或 {"id": None}（还没成功导出过）。
        导出记录里存的是「导出当时用的产物」，和这里一比就知道是不是旧产物：
        值不同 = 数据后来又重新导出过，这条结果已经过期。
        """
        ids = [str(i) for i in (datalist_ids or []) if i]
        if not ids:
            return {}
        in_ids = ",".join(":d%d" % n for n in range(len(ids)))
        kind = TaskType.LEROBOT if task_type is None else int(task_type)
        rows = db.session.execute(text(f"""
            SELECT jobParams
            FROM `t_shujujob`
            WHERE jobType = :batch AND isDeleted = 0 AND status = :success
              AND (mdDatalistId IN ({in_ids})
                   OR JSON_OVERLAPS(JSON_EXTRACT(jobParams, '$.batchItems'),
                                    CAST(:ids_json AS JSON)))
              AND JSON_UNQUOTE(JSON_EXTRACT(jobParams, '$.taskType')) = :taskType
            ORDER BY modifiedOn
        """), {**{"d%d" % n: v for n, v in enumerate(ids)},
               "ids_json": json.dumps([{"datalistId": i} for i in ids]),
               "batch": JobType.BATCH,
               "success": int(JobStatus.SUCCESS),
               "taskType": str(kind)}).mappings().fetchall()
        # 同一数据同种导出会有多条历史（每次导出新一条），按 modifiedOn 取最后即最新
        latest = {i: None for i in ids}
        for r in rows:
            params_ = _load_params(r["jobParams"])
            single = params_.get("artifactObjectKey")
            merged = params_.get("batchArtifacts") or {}
            if not isinstance(merged, dict):
                merged = {}
            for i in ids:
                artifact = merged.get(i) or single
                if artifact:
                    latest[i] = artifact
        return latest

    def _names(self, datalist_ids: list[str]) -> dict:
        """datalistId -> 上传名称（c_wenjianmingcheng）。查不到的不出现在结果里。"""
        ids = [str(i) for i in (datalist_ids or []) if i]
        if not ids:
            return {}
        in_ids = ",".join(":d%d" % n for n in range(len(ids)))
        rows = db.session.execute(text(f"""
            SELECT datalistId, c_wenjianmingcheng FROM `lowcode_copy`.`t_datalist`
            WHERE datalistId IN ({in_ids})
        """), {"d%d" % n: v for n, v in enumerate(ids)}).mappings().fetchall()
        return {r["datalistId"]: r["c_wenjianmingcheng"] for r in rows if r["c_wenjianmingcheng"]}

    def current_export(self, datalist_id: str, task_type: int) -> Optional[dict]:
        """某个数据当前最新的一次导出（同类型的 batch 任务）。

        每次导出都会新建一条，所以同一数据同类型会累积多条历史；「当前」指
        创建时间最新的那条。导出页用它判断「有没有任务还在跑」（并发在跑时
        把导出按钮禁用），也用它展示最近一次的结果/报错。
        只看同 taskType 的 batch（lerobot / hdf5 分开，互不影响）；
        仍在处理中或失败的也会返回，由前端按 status 展示进度或错误。
        """
        return self._current_exports([datalist_id], task_type).get(str(datalist_id))

    def _current_exports(self, datalist_ids: list[str], task_type: int = None) -> dict:
        """批量版 current_export：datalistId -> 它最新那条符合条件的 batch。

        一次查询取全部，避免对每个数据各查一遍（每个都要签产物链接、查名称）。
        多数据导出时 mdDatalistId 只是第一个数据，其余的要靠 batchItems 找：
        所以先按 mdDatalistId 查，再按 batchItems 里的成员补齐，取两者里更新的。
        """
        ids = [str(i) for i in (datalist_ids or []) if i]
        if not ids:
            return {}
        in_ids = ",".join(":d%d" % n for n in range(len(ids)))
        params = {"d%d" % n: v for n, v in enumerate(ids)}
        # batchItems 里带这个数据的批（mdDatalistId 不是它的情况）
        member = " OR ".join(
            "JSON_CONTAINS(COALESCE(jobParams, '[]'), "
            "JSON_OBJECT('datalistId', :d%d), '$.batchItems')" % n
            for n in range(len(ids))
        )
        sql = f"""
            SELECT jobId, mdDatalistId, jobType, jobParams, status, errorMessage,
                   createdOn, modifiedOn
            FROM `t_shujujob`
            WHERE jobType = :batch AND isDeleted = 0
              AND (mdDatalistId IN ({in_ids}) OR ({member}))
        """
        params["batch"] = JobType.BATCH
        if task_type is not None:
            sql += " AND JSON_UNQUOTE(JSON_EXTRACT(jobParams, '$.taskType')) = :taskType"
            params["taskType"] = str(int(task_type))
        sql += " ORDER BY createdOn DESC"
        rows = db.session.execute(text(sql), params).mappings().fetchall()

        latest = {}
        for r in rows:
            item = _as_dict(r)
            params_ = _load_params(item.pop("jobParams", None))
            item["jobKind"] = params_.get("jobKind") or ""
            item["taskType"] = params_.get("taskType")
            item["batchId"] = params_.get("batchId")
            batch_ids = [s.get("datalistId") for s in params_.get("batchItems") or []]
            item["sourceIds"] = batch_ids or [item["mdDatalistId"]]
            names = self._names(item["sourceIds"])
            item["sourceNames"] = [names.get(i) or i for i in item["sourceIds"]]
            item["artifact"] = self._artifact(item, params_)
            item["createdOn"] = _fmt_time(item.get("createdOn"))
            item["modifiedOn"] = _fmt_time(item.get("modifiedOn"))
            # 已按 createdOn 倒序：一条批记录可能同时属于多个数据，
            # 每个数据各自第一次遇到它就是它最新的那条
            for did in item["sourceIds"]:
                key = str(did)
                if key in ids and key not in latest:
                    latest[key] = item
        return latest

    def count_running(self, job_type: str) -> int:
        row = db.session.execute(text("""
            SELECT COUNT(1) FROM `t_shujujob`
            WHERE jobType = :jobType AND status = :processing AND isDeleted = 0
        """), {"jobType": job_type,
                "processing": int(JobStatus.PROCESSING)}).first()
        return int(row[0]) if row else 0

    def count_pending(self, job_type: str) -> int:
        row = db.session.execute(text("""
            SELECT COUNT(1) FROM `t_shujujob`
            WHERE jobType = :jobType AND status = :pending AND isDeleted = 0
        """), {"jobType": job_type,
                "pending": int(JobStatus.PENDING)}).first()
        return int(row[0]) if row else 0

    def count_by_status(self, status, job_type: str = None) -> int:
        """按状态统计任务数；给 job_type 时只统计该类（监控面板用）。"""
        sql = """
            SELECT COUNT(1) FROM `t_shujujob`
            WHERE status = :status AND isDeleted = 0
        """
        params = {"status": int(status)}
        if job_type:
            sql += " AND jobType = :jobType"
            params["jobType"] = job_type
        row = db.session.execute(text(sql), params).first()
        return int(row[0]) if row else 0
