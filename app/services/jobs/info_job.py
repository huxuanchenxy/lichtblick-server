# -*- coding: utf-8 -*-
"""读取 mcap 文件信息（时长、大小、话题列表等）的 Job。

状态：骨架，功能待实现。run() 里抛出明确的 NotImplementedError 说明，
调度器会按「可重试」处理（最终进入失败），不会静默吞掉任务。

计划：
  InfoJob.run
    -> _download                  从 MinIO 拉到本地缓存
    -> to_mcap                    .bag 先转 .mcap（同 normalize_job）
    -> probe_mcap(local)          TODO 实现，见下方注释
      返回值会被 JobRepo.succeed 回写到本任务的 jobParams，
      后续任务 / 前端通过 GET /other/jobs 直接读到。
      建议字段：
        size              文件大小（字节）
        startTime / endTime 首末消息时间（log_time，秒）
        durationSec       时长（秒）
        messageCount      消息总数
        topicCount        话题数
        topics            [{
                              "topic": "/joint_states",
                              "schema": "sensor_msgs/msg/JointState",
                              "messageCount": 1250,
                              "startTime": ..., "endTime": ...,
                              "durationSec": ...,
                              "hz": 29.8
                          }, ...]
"""
from app.constants import JobType
from app.services.jobs.base import FatalError, Job


def probe_mcap(local_path, log) -> dict:
    """读取 mcap 元信息，返回 dict（字段见模块注释）。TODO 实现。"""
    raise NotImplementedError("mcap 信息读取尚未实现")


class InfoJob(Job):
    """读取 mcap 元信息（时长、大小、话题等），结果写回本任务 jobParams。"""
    job_type = JobType.INFO
    max_running = 2
    lease_seconds = 1800

    def run(self, job, log):
        params = job.get("jobParams") or {}
        bucket = params.get("bucket")
        object_key = params.get("mcapObjectKey") or params.get("objectKey")
        if not bucket or not object_key:
            raise FatalError("任务参数缺少 bucket / objectKey")

        log.info(f"读取文件信息：{bucket}/{object_key}")
        # 实现时：
        #   from app.services.jobs.normalize_job import _download, to_mcap
        #   local = to_mcap(_download(bucket, object_key))
        #   return probe_mcap(local, log)
        raise NotImplementedError(f"mcap 信息读取尚未实现：{bucket}/{object_key}")
