# -*- coding: utf-8 -*-
"""上传入库后的任务分派。

规则（只按上传文件本身的后缀判断，简单固定）：
  .bag  -> normalize -> info -> quality    bag 先转 mcap，再读信息，再质检
  .mcap -> info -> quality                 先读信息，再质检
  其它  -> 不创建任何任务，只入库

info 放在 quality 前面：质检会整文件解码，耗时明显大于读元信息，
先把轻量的信息拿给前端展示。

只看「文件原样」，不看目标格式（TaskType）；convert 等后续任务以后需要时再加。
dispatch 只写 t_shujujob，不下载/不处理；是否 commit 由调用方决定
（insertdatalist 与 t_datalist 插入共用同一个事务）。
"""
import logging
from dataclasses import dataclass, field

from app.constants import JobType
from app.repos.job_repo import JobRepo
from app.services.file_type import FileType, detect

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class JobSpec:
    job_type: str
    params: dict = field(default_factory=dict)
    max_retry: int = 3


# 默认动作序列：后一条依赖前一条（enqueue_chain 串 dependsOn）
DEFAULT_ACTIONS = {
    FileType.BAG: [JobType.NORMALIZE, JobType.INFO, JobType.QUALITY],
    FileType.MCAP: [JobType.INFO, JobType.QUALITY],
    FileType.OTHER: [],
}


class Dispatcher:
    def __init__(self, repo: JobRepo = None):
        self.repo = repo or JobRepo()

    def build_steps(self, file_type: FileType) -> list[JobSpec]:
        """把文件类型翻译成有序的 JobSpec 列表。"""
        return [JobSpec(action, {}, max_retry=3)
                for action in DEFAULT_ACTIONS.get(file_type, [])]

    def dispatch(self, datalist_id: str, filename: str, base_params: dict,
                 payload: dict = None, commit: bool = False) -> list[dict]:
        """在 t_shujujob 里建出整条任务链，返回 [{"jobId","jobType","dependsOn"}]。

        base_params 至少包含 bucket / objectKey，会合并进每条任务的 jobParams。
        payload 目前不参与分派（保留参数，方便以后加前端偏好）。
        """
        file_type = detect(filename, object_key=base_params.get("objectKey", ""))
        base = {
            "bucket": base_params.get("bucket"),
            "objectKey": base_params.get("objectKey"),
            "filename": filename,
            "fileType": file_type.value,
            "deviceId": base_params.get("deviceId"),
            "userid": base_params.get("userid"),
        }
        steps = self.build_steps(file_type)
        if not steps:
            logger.info(f"文件 {filename} 类型为 {file_type.value}，不创建处理任务")
            return []

        chain = self.repo.enqueue_chain(
            md_datalist_id=datalist_id,
            steps=[{"jobType": s.job_type, "params": s.params, "maxRetry": s.max_retry}
                   for s in steps],
            base_params=base,
            created_by=base.get("userid"),
            commit=commit,
        )
        logger.info(f"文件 {datalist_id} 分派任务：{[c['jobType'] for c in chain]}")
        return chain
