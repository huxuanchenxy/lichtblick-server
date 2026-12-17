# -*- coding: utf-8 -*-
"""统一任务表 t_shujujob 的读写。

调度器只通过这里操作任务状态；业务 Job 不直接碰 t_shujujob。
所有方法默认使用当前 db.session，调用方可自行决定 commit 时机：
  - Dispatcher.enqueue_chain 只在内存里 add，不提交（与 t_datalist 插入同事务）
  - 调度器每步单独 commit（claim / succeed / fail 各自落库）
"""
import json
import uuid
from datetime import datetime, timedelta
from typing import Iterable, Optional

from sqlalchemy import text

from app.constants import JobStatus, JobType
from app.extensions import db
from app.models import DataJob


def new_job_id() -> str:
    return f"0001018-{uuid.uuid4().hex}"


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
        commit: bool = False,
    ) -> str:
        """追加一条待处理任务，返回 jobId。

        同一文件同一类型只允许一条有效任务（uk_dedupe）：已存在时直接返回原 jobId，
        不重复创建，因此重复调用 /insertdatalist 不会重复处理。
        """
        existing = self._find_active(md_datalist_id, job_type)
        if existing:
            return existing

        now = datetime.now()
        job = DataJob(
            jobId=new_job_id(),
            mdDatalistId=md_datalist_id,
            jobType=job_type,
            jobParams=job_params or {},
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
            db.session.commit()
        return job.jobId

    def enqueue_chain(
        self,
        md_datalist_id: str,
        steps: Iterable[dict],
        base_params: Optional[dict] = None,
        created_by: Optional[str] = None,
        commit: bool = False,
    ) -> list[dict]:
        """按顺序写入一条任务链，后一条 dependsOn 前一条。

        steps: [{"jobType": "normalize", "params": {...}, "maxRetry": 3}, ...]
        返回 [{"jobId","jobType","dependsOn"}]，与传入顺序一致。
        """
        base = dict(base_params or {})
        previous: Optional[str] = None
        result = []
        for step in steps:
            params = {**base, **(step.get("params") or {})}
            job_id = self.enqueue(
                md_datalist_id=md_datalist_id,
                job_type=step["jobType"],
                job_params=params,
                depends_on=previous,
                max_retry=int(step.get("maxRetry", 3)),
                created_by=created_by,
            )
            result.append({
                "jobId": job_id,
                "jobType": step["jobType"],
                "dependsOn": previous,
            })
            previous = job_id
        if commit:
            db.session.commit()
        return result

    def _find_active(self, md_datalist_id: str, job_type: str) -> Optional[str]:
        sql = text("""
            SELECT jobId FROM `t_shujujob`
            WHERE mdDatalistId = :mdDatalistId AND jobType = :jobType AND isDeleted = 0
            LIMIT 1
        """)
        row = db.session.execute(sql, {
            "mdDatalistId": md_datalist_id,
            "jobType": job_type,
        }).first()
        return row[0] if row else None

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
        sql = text("""
            UPDATE `t_shujujob` j
            JOIN (
                SELECT jobId FROM `t_shujujob`
                WHERE status = :pending AND jobType = :jobType AND isDeleted = 0
                  AND (dependsOn IS NULL OR EXISTS (
                        SELECT 1 FROM (SELECT jobId, status, isDeleted FROM `t_shujujob`) p
                        WHERE p.jobId = dependsOn
                          AND p.status = :success
                          AND p.isDeleted = 0))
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
        params = dict(job.get("jobParams") or {})
        if result:
            params.update(result)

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
                next_params.setdefault("objectKey", result["objectKey"])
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
        rows = db.session.execute(text("""
            SELECT jobId, jobType, dependsOn, status, retryCount, maxRetry,
                   errorMessage, createdOn, modifiedOn
            FROM `t_shujujob`
            WHERE mdDatalistId = :datalistId AND isDeleted = 0
            ORDER BY createdOn
        """), {"datalistId": datalist_id}).mappings().fetchall()
        return [dict(r) for r in rows]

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
