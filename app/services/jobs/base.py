# -*- coding: utf-8 -*-
"""Job 基类与注册表。

新增一种后台处理服务：
  1. 继承 Job，设 job_type / max_running / lease_seconds，实现 run(job, log)
  2. 在 app/services/jobs/__init__.py 里注册
  3. 在 app/services/dispatcher.py 的分派规则里加一行
调度器（app/schedule/job_scheduler.py）不需要认识具体业务。
"""
import logging
from datetime import datetime
from typing import Any

from app.utils.memory_log import MemoryLog

logger = logging.getLogger(__name__)


class SoftError(Exception):
    """可重试的业务错误：文件暂时不可读、依赖服务抖动等。"""


class FatalError(Exception):
    """不可重试的业务错误：文件格式不支持、上游数据缺失等。"""


class Job:
    job_type: str = ""
    max_running: int = 1
    lease_seconds: int = 1800

    def run(self, job: dict, log: MemoryLog) -> Any:
        """业务实现。

        job 为 t_shujujob 的一行（dict，jobParams 已反序列化）。
        成功 return（可选返回 dict，如 {"mcapObjectKey": "..."} 会被回填到后续任务）；
        失败直接 raise SoftError / FatalError / 任意异常。
        不要在这里写 t_shujujob 状态或 t_rizhi，调度器统一负责。
        """
        raise NotImplementedError

    # 可选钩子
    def before(self, job: dict, log: MemoryLog) -> None:
        pass

    def after(self, job: dict, log: MemoryLog) -> None:
        pass


class JobRegistry:
    _jobs: dict[str, Job] = {}

    @classmethod
    def register(cls, job: Job) -> Job:
        if not job.job_type:
            raise ValueError("Job.job_type 不能为空")
        cls._jobs[job.job_type] = job
        return job

    @classmethod
    def get(cls, job_type: str) -> Job | None:
        return cls._jobs.get(job_type)

    @classmethod
    def all(cls) -> dict[str, Job]:
        return dict(cls._jobs)


def worker_id() -> str:
    import os
    return f"{os.getpid()}"
