# -*- coding: utf-8 -*-
"""Job 实现。

约定（见 app/services/jobs/base.py）：
  - 只做业务，不写 t_shujujob 状态、不写 t_rizhi；
  - 成功可返回 dict（如 {"mcapObjectKey": ...}）由 JobRepo.succeed 回填后续任务；
  - 失败用 SoftError（可重试）/ FatalError（不可重试），其它异常按可重试处理。

任务链（见 app/services/dispatcher.py）：
  .bag  -> normalize -> info -> quality
  .mcap -> info -> quality
  其它  -> 不建任务
  导出（前端点按钮）-> 一条 batch 任务

每个 Job 单独一个文件，调用链上的函数都放在该文件里、可独立阅读：
  normalize_job.py  .bag -> .mcap           NormalizeJob
  info_job.py       mcap 元信息             InfoJob
  quality_job.py    mcap 质检               QualityJob
  batch_job.py      导出：转换 + 合并        BatchJob
                    （convert_job.py 只放转换实现，由 batch_job 调用）

本文件只负责注册，新加 Job：建文件、实现 Job 子类，然后在这里注册（顺序即启动顺序）。
"""
from app.services.jobs.base import FatalError, Job, JobRegistry, SoftError
from app.services.jobs.normalize_job import NormalizeJob
from app.services.jobs.info_job import InfoJob
from app.services.jobs.quality_job import QualityJob
from app.services.jobs.batch_job import BatchJob


JobRegistry.register(NormalizeJob())
JobRegistry.register(InfoJob())
JobRegistry.register(QualityJob())
JobRegistry.register(BatchJob())

__all__ = ["Job", "JobRegistry", "SoftError", "FatalError",
           "NormalizeJob", "InfoJob", "QualityJob", "BatchJob"]
