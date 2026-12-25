# -*- coding: utf-8 -*-
"""上传入库后的任务分派。

规则（只按上传文件本身的后缀判断，简单固定）：
  .bag  -> normalize -> info -> quality    bag 先转 mcap，再读信息，再质检
  .mcap -> info -> quality                 先读信息，再质检
  其它  -> 不创建任何任务，只入库

info 放在 quality 前面：质检会整文件解码，耗时明显大于读元信息，
先把轻量的信息拿给前端展示。

上传链路只看「文件原样」，不看目标格式（TaskType）。
前端触发类任务走独立方法，不参与上传分派：
  dispatch_convert_batch  一次导出 -> 一条 batch 任务（内部逐个转换，多个时合并）
dispatch 只写 t_shujujob，不下载/不处理；是否 commit 由调用方决定
（insertdatalist 与 t_datalist 插入共用同一个事务）。
"""
import logging
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from app.constants import JobType, TaskType
from app.repos.job_repo import JobRepo
from app.services.file_type import FileType, detect

logger = logging.getLogger(__name__)


def new_batch_id() -> str:
    """本次导出/上传的批次号。jobId 按它算，所以每次都是一条新任务。

    格式：B + 时间戳 + 8 位随机，例 B20261225090315-7682a744。
    """
    return f"B{datetime.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:8]}"


@dataclass(frozen=True)
class JobSpec:
    job_type: str
    params: dict = field(default_factory=dict)
    max_retry: int = 3
    job_kind: str = ""          # convert 的 lerobot/hdf5；其它任务为空
    dedupe: dict = field(default_factory=dict)  # 额外的去重维度（如标注版本）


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
            # 上传也是一次新的分派：带上批次号，jobId 才每次都不同。
            # 同一文件重复上传时，旧的上传链（还没跑完的）会被标记删除。
            "batchId": new_batch_id(),
        }
        steps = self.build_steps(file_type)
        if not steps:
            logger.info(f"文件 {filename} 类型为 {file_type.value}，不创建处理任务")
            return []

        chain = self.repo.enqueue_chain(
            md_datalist_id=datalist_id,
            steps=[{"jobType": s.job_type, "jobKind": s.job_kind,
                    "params": s.params, "maxRetry": s.max_retry}
                   for s in steps],
            base_params=base,
            created_by=base.get("userid"),
            commit=commit,
        )
        logger.info(f"文件 {datalist_id} 分派任务："
                    f"{[(c['jobType'], c['jobKind']) for c in chain]}")
        return chain

    def dispatch_convert_batch(self, items: list[dict], task_type: int,
                               commit: bool = True) -> dict:
        """一次请求传多个数据：只建**一条** batch 任务，所有数据在里面排着做。

        items: [{"datalistId","bucket","objectKey","filename","deviceId","userid"}]
        返回 {"batchId", "jobId", "jobType", "jobKind", "dependsOn"}。

        t_shujujob 里只有这一行（jobType=batch），不再为每个数据各建一条 convert、
        也不再预建一条 merge：导出页看到的就是「这次导出」的一条记录，
        产物是最终那份数据集（多个数据时是合并后的）。中间过程不落库、不上传。
        """
        items = [i for i in (items or []) if i and i.get("datalistId")]
        if not items:
            raise ValueError("datalistId 不能为空")
        kinds = {int(TaskType.LEROBOT): "lerobot", int(TaskType.HDF5): "hdf5"}
        kind = kinds.get(int(task_type))
        if kind is None:
            raise ValueError(f"不支持的任务类型: {task_type}")

        batch_id = new_batch_id()
        # 只留导出真正要用的字段，jobParams 里不塞无关内容
        batch_items = [{
            "datalistId": i["datalistId"],
            "bucket": i.get("bucket"),
            "objectKey": i.get("objectKey"),
            "mcapObjectKey": i.get("mcapObjectKey"),
            "filename": i.get("filename"),
            "deviceId": i.get("deviceId"),
        } for i in items]
        params = {
            "bucket": items[0].get("bucket"),
            "objectKey": items[0].get("objectKey"),
            "filename": items[0].get("filename"),
            "userid": items[0].get("userid"),
            "taskType": int(task_type),
            "batchId": batch_id,
            "batchItems": batch_items,
        }
        # mdDatalistId 只能挂一个：取第一个，完整清单在 batchItems（与 merge 的约定一致）
        job_id = self.repo.enqueue(
            md_datalist_id=str(items[0]["datalistId"]),
            job_type=JobType.BATCH,
            job_params=params,
            created_by=items[0].get("userid"),
            job_kind=kind,
            commit=commit,
        )
        logger.info(f"批次 {batch_id} 分派 batch/{kind}：{len(items)} 个数据 -> {job_id}")
        return {"batchId": batch_id, "jobId": job_id, "jobType": JobType.BATCH,
                "jobKind": kind, "dependsOn": None}
