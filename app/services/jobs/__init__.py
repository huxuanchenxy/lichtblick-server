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

每个 Job 单独一个文件，调用链上的函数都放在该文件里、可独立阅读：
  normalize_job.py  .bag -> .mcap           NormalizeJob
  quality_job.py    mcap 质检               QualityJob
  convert_job.py    mcap -> LeRobot/HDF5    ConvertJob
  merge_job.py      多个 LeRobot -> 一个    MergeJob

本文件只负责注册，新加 Job：建文件、实现 Job 子类，然后在这里注册（顺序即启动顺序）。
"""
from app.services.jobs.base import FatalError, Job, JobRegistry, SoftError
from app.services.jobs.normalize_job import NormalizeJob
from app.services.jobs.info_job import InfoJob
from app.services.jobs.quality_job import QualityJob
from app.services.jobs.convert_job import ConvertJob
from app.services.jobs.merge_job import MergeJob


JobRegistry.register(NormalizeJob())
JobRegistry.register(InfoJob())
JobRegistry.register(QualityJob())
JobRegistry.register(ConvertJob())
JobRegistry.register(MergeJob())

__all__ = ["Job", "JobRegistry", "SoftError", "FatalError",
           "NormalizeJob", "InfoJob", "QualityJob", "ConvertJob", "MergeJob"]
