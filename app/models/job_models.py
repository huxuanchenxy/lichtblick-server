# -*- coding: utf-8 -*-
"""统一任务表 t_shujujob 的 ORM 模型。

上传入库时由 Dispatcher 在同一事务里写入一条或多条任务（链式，见 dependsOn），
调度器（app/schedule/job_scheduler.py）只认这张表：claim -> run -> succeed/fail。

表结构说明见 scripts/create_job_table.sql；
注意 init_db（db.create_all）不会为 t_datalist 之类老表建新列，这里只新建表。
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import (BigInteger, DateTime, Index, Integer, JSON, SmallInteger,
                        String, Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class DataJob(Base):
    __tablename__ = 't_shujujob'
    __table_args__ = (
        UniqueConstraint('jobId', name='uk_jobId'),
        UniqueConstraint('mdDatalistId', 'jobType', 'isDeleted', name='uk_dedupe'),
        Index('idx_claim', 'status', 'jobType', 'isDeleted', 'createdOn'),
        Index('idx_depends', 'dependsOn', 'status'),
        Index('idx_lease', 'status', 'leaseUntil'),
    )

    id: Mapped[int] = mapped_column(BigInteger, name="autoId", primary_key=True, autoincrement=True)
    jobId: Mapped[str] = mapped_column(String(64), name="jobId")
    mdDatalistId: Mapped[str] = mapped_column(String(64), name="mdDatalistId")
    jobType: Mapped[str] = mapped_column(String(32), name="jobType")
    # jobParams 里冗余存 bucket/objectKey 等，Job 不再从 c_fileLocationMinio 的预签名 URL 反解析
    jobParams: Mapped[Optional[dict]] = mapped_column(JSON, name="jobParams", nullable=True)
    # 前置 jobId：为 NULL 表示可立即认领；否则要等前置 job 成功
    dependsOn: Mapped[Optional[str]] = mapped_column(String(64), name="dependsOn", nullable=True)
    status: Mapped[int] = mapped_column(SmallInteger, name="status", default=1)
    retryCount: Mapped[int] = mapped_column(Integer, name="retryCount", default=0)
    maxRetry: Mapped[int] = mapped_column(Integer, name="maxRetry", default=3)
    # 处理中租约：到期仍未被续租则视为 worker 掉线，可被 reclaim
    leaseUntil: Mapped[Optional[datetime]] = mapped_column(DateTime, name="leaseUntil", nullable=True)
    errorMessage: Mapped[Optional[str]] = mapped_column(Text, name="errorMessage", nullable=True)
    createdOn: Mapped[Optional[datetime]] = mapped_column(DateTime, name="createdOn", nullable=True)
    createdBy: Mapped[Optional[str]] = mapped_column(String(40), name="createdBy", nullable=True)
    modifiedOn: Mapped[Optional[datetime]] = mapped_column(DateTime, name="modifiedOn", nullable=True)
    modifiedBy: Mapped[Optional[str]] = mapped_column(String(40), name="modifiedBy", nullable=True)
    isDeleted: Mapped[int] = mapped_column(SmallInteger, name="isDeleted", default=0)
