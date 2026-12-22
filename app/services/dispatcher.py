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
  dispatch_convert  单个数据 mcap -> LeRobot/HDF5
  dispatch_convert_batch  多个数据各建一条 convert（同一 batchId）
  maybe_dispatch_merge    同批 convert 全成功后自动建 merge
  dispatch_merge    多个已转换数据集 -> 一个数据集
dispatch 只写 t_shujujob，不下载/不处理；是否 commit 由调用方决定
（insertdatalist 与 t_datalist 插入共用同一个事务）。
"""
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from app.constants import JobType
from app.repos.job_repo import JobRepo, make_job_id
from app.services.file_type import FileType, detect

logger = logging.getLogger(__name__)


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

    def dispatch_convert(self, datalist_id: str, base_params: dict,
                         task_type: int, commit: bool = True,
                         batch_id: str = None) -> dict:
        """前端点按钮导出：不需要画像和文件类型，直接建一条 convert 任务。

        task_type: TaskType.LEROBOT(2) / HDF5(3)，存进 jobParams.taskType，
                   lerobot / hdf5 两种导出互不覆盖（jobId 里带 jobKind）。
        batch_id:  同一次请求里多个 convert 的批次号；同批 convert 全成功后
                   由 maybe_dispatch_merge 自动建 merge。单个数据不传。
        """
        from app.constants import TaskType

        kinds = {int(TaskType.LEROBOT): "lerobot", int(TaskType.HDF5): "hdf5"}
        kind = kinds.get(int(task_type))
        if kind is None:
            raise ValueError(f"不支持的任务类型: {task_type}")

        file_type = detect(base_params.get("filename", ""))
        base = {
            "bucket": base_params.get("bucket"),
            "objectKey": base_params.get("objectKey"),
            "mcapObjectKey": base_params.get("mcapObjectKey"),
            "filename": base_params.get("filename"),
            "fileType": file_type.value,
            "deviceId": base_params.get("deviceId"),
            "userid": base_params.get("userid"),
            "taskType": int(task_type),
        }
        if batch_id:
            base["batchId"] = batch_id
        chain = self.repo.enqueue_chain(
            md_datalist_id=datalist_id,
            steps=[{"jobType": JobType.CONVERT, "jobKind": kind, "params": {}, "maxRetry": 3}],
            base_params=base,
            created_by=base.get("userid"),
            commit=commit,
        )
        logger.info(f"文件 {datalist_id} 分派 convert/{kind}"
                    + (f"（批次 {batch_id}）" if batch_id else ""))
        return chain[0]

    def dispatch_convert_batch(self, items: list[dict], task_type: int,
                               commit: bool = True) -> dict:
        """一次请求传多个数据：每个建一条 convert，共用同一个 batchId。

        items: [{"datalistId","bucket","objectKey","filename","deviceId","userid"}]
        返回 {"batchId", "jobs": [convert 任务...]}。
        merge 不在这里建：要等同批 convert 全部成功（见 maybe_dispatch_merge）。
        """
        items = [i for i in (items or []) if i and i.get("datalistId")]
        if not items:
            raise ValueError("datalistId 不能为空")

        batch_id = f"B{datetime.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:8]}"
        jobs = []
        for item in items:
            job = self.dispatch_convert(
                datalist_id=item["datalistId"],
                base_params=item,
                task_type=task_type,
                commit=False,
                batch_id=batch_id,
            )
            jobs.append(job)
        if commit:
            from app.extensions import db

            db.session.commit()
        logger.info(f"批次 {batch_id} 分派 {len(jobs)} 个 convert/{task_type}")
        return {"batchId": batch_id, "jobs": jobs}

    def maybe_dispatch_merge(self, batch_id: str, commit: bool = True) -> Optional[dict]:
        """同批 convert 全部成功后自动建 merge；否则返回 None。

        由调度器在每条 convert 成功后调用一次（幂等，重复调用不会重复建）。
          - 批内还有待处理/处理中 -> 不建，等最后一个成功
          - 批内有失败 -> 不建，避免拿残缺的一组合并
          - 批内不足两个成功产物 -> 不建（单个数据的批次不需要合并）
        只合并 jobKind=lerobot 的产物（HDF5 不是 LeRobot 目录结构，不能合并）。
        """
        from app.constants import JobStatus

        if not batch_id:
            return None
        batch = self.repo.list_batch(batch_id, JobType.CONVERT)
        lerobot = [j for j in batch
                   if (j.get("jobParams") or {}).get("jobKind") == "lerobot"]
        if len(lerobot) < 2:
            return None
        for job in lerobot:
            if int(job.get("status") or 0) != int(JobStatus.SUCCESS):
                return None

        sources = []
        for job in lerobot:
            params = job.get("jobParams") or {}
            object_key = params.get("artifactObjectKey")
            if not object_key:
                logger.warning(f"批次 {batch_id} 的 convert 没有产物：{job['jobId']}")
                return None
            sources.append({
                "datalistId": job["mdDatalistId"],
                "filename": params.get("filename"),
                "bucket": params.get("bucket"),
                "objectKey": object_key,
                "userid": params.get("userid"),
            })
        result = self.dispatch_merge(sources=sources, commit=commit, batch_id=batch_id)
        logger.info(f"批次 {batch_id} 的 convert 全部成功，自动建 merge：{result['jobId']}")
        return result

    def dispatch_merge(self, sources: list[dict], commit: bool = True,
                       batch_id: str = None) -> dict:
        """前端点按钮合并：把多个已转换好的 LeRobot 数据集合成一个。

        sources: [{"datalistId","bucket","objectKey"}]，objectKey 是各数据集
                 convert 任务上传的 tar.gz 产物。
        batch_id: 自动合并（同批 convert 全成功）时传入，写进 jobParams.batchId，
                  这样按批次能同时查到这组 convert 和由此产生的 merge。
                  手动合并不传，按数据（mdDatalistId）查即可。
        一行任务只能挂一个 mdDatalistId，所以 mdDatalistId 取第一个源，
        完整列表放 jobParams.sources；去重维度用排序后的 datalistId 拼接，
        同一组数据重复点幂等，换一组数据得到新任务。
        """
        from app.constants import TaskType

        sources = [s for s in (sources or []) if s and s.get("datalistId")
                   and s.get("bucket") and s.get("objectKey")]
        if len(sources) < 2:
            raise ValueError("合并至少需要两个已转换好的数据集")

        # 去重维度 = 排序后的 (datalistId, 产物 objectKey) 全串。
        # 只带 datalistId 的话，数据重新导出后产物变了、维度却没变，
        # 会撞回旧 jobId，永远拿不到新产物的合并结果。
        # 产物名里带时间戳（xxx-lerobot-20261221_151923.tar.gz），所以新导出自然得到新 jobId。
        key_items = sorted((str(s["datalistId"]), str(s["objectKey"])) for s in sources)
        ids = [i for i, _ in key_items]
        job_id = make_job_id(ids[0], JobType.MERGE,
                             ",".join(f"{i}@{k}" for i, k in key_items))
        if self.repo.get(job_id):
            logger.info(f"merge 任务已存在，复用：{job_id}")
            return {"jobId": job_id, "jobType": JobType.MERGE,
                    "jobKind": "merged", "dependsOn": None, "created": False}

        # filename 只用于日志/错误信息里标识是哪个数据，不参与去重
        params = {
            "bucket": sources[0]["bucket"],
            "objectKey": sources[0]["objectKey"],
            "jobKind": "merged",
            "sources": [
                {"datalistId": str(s["datalistId"]),
                 "filename": s.get("filename"),
                 "bucket": s["bucket"],
                 "objectKey": s["objectKey"]}
                for s in sources
            ],
        }
        if batch_id:
            params["batchId"] = batch_id
        # 合并只吃 LeRobot 产物，taskType 固定 2。带上它导出页才能用
        # 「每个源最新 LeRobot 产物」和记录里的产物比对，判断合并是否过期
        params["taskType"] = int(TaskType.LEROBOT)
        self.repo.enqueue(
            md_datalist_id=str(sources[0]["datalistId"]),
            job_type=JobType.MERGE,
            job_params=params,
            max_retry=3,
            created_by=sources[0].get("userid"),
            job_kind="merged",
            dedupe_key=(ids[0], JobType.MERGE,
                        ",".join(f"{i}@{k}" for i, k in key_items)),
            commit=commit,
        )
        logger.info(f"分派 merge：{len(sources)} 个数据集 -> {ids[0]}")
        return {"jobId": job_id, "jobType": JobType.MERGE,
                "jobKind": "merged", "dependsOn": None, "created": True}
