# -*- coding: utf-8 -*-
"""一次导出多个数据：一个笼统任务干完所有活（自带完整调用链）。

  BatchJob.run（t_shujujob 里只有这一行 jobType=batch）
    -> 逐个数据 convert()（复用 convert_job 的完整转换链）
         mcap -> LeRobot 数据集目录（临时目录，不上传）
    -> 单个数据：直接打包上传，也就是这条 batch 的产物
    -> 多个数据：LeRobotMergerV21 合并成一个数据集，再打包上传
    -> 返回 {"objectKey", "items":[每个数据的结果]}

为什么是一个任务而不是「每个数据一条 convert + 一条 merge」：
  导出页只需要「这次导出」的一条记录，用户要的是最终那一份数据集。
  中间产物没有任何人下载，不单独占 t_shujujob，也不上传到 MinIO。

失败语义（与其它 Job 一致）：
  - 某个数据处理不了（没机器人配置、格式不支持）-> FatalError，重试也没用
  - 网络/磁盘等临时问题 -> SoftError
  - 重试是整条 batch 从头跑（已成功的部分不落库，会在临时目录里重复算），
    但导出本来就是低频操作，换来的是记录简单、无中间态

只做业务：不写 t_shujujob 状态、不写 t_rizhi。
"""
import shutil
import tempfile
from pathlib import Path

from app.constants import JobType, TaskType
from app.converter.lerobot_merge import LeRobotMergerV21
from app.services.jobs.base import FatalError, Job, SoftError
from app.services.jobs.convert_job import _load_marks_list, _load_task_desc, convert
from app.services.jobs.normalize_job import _upload_tarball
from app.utils.dataset_label import dataset_desc as _dataset_desc


_SUBNAME = {int(TaskType.LEROBOT): "lerobot", int(TaskType.HDF5): "hdf5"}


# ---------------------------------------------------------------- 纯函数
def export_batch(items: list[dict], task_type: int, log) -> dict:
    """items: [{"datalistId","bucket","objectKey","filename","deviceId"}]。

    返回 {"objectKey", "items": [{"datalistId","objectKey"}]}。
    单个数据时 items 里就是它自己的产物。
    """
    items = [i for i in (items or []) if i and i.get("datalistId")]
    if not items:
        raise FatalError("没有要导出的数据（jobParams.batchItems 为空）")

    subname = _SUBNAME.get(int(task_type))
    if subname is None:
        names = "、".join(_dataset_desc(i) for i in items)
        raise FatalError(f"不支持的导出格式：{task_type}（数据 {names}）")

    names = "、".join(_dataset_desc(i) for i in items)
    log.info(f"开始导出 {len(items)} 个数据（{subname}）：{names}")

    work_root = Path(tempfile.mkdtemp(prefix="export_batch_"))
    produced: list[dict] = []
    try:
        for item in items:
            did = item["datalistId"]
            result = convert(
                bucket_name=item.get("bucket"),
                object_name=item.get("objectKey"),
                deviceid=item.get("deviceId"),
                fileid=did,
                tasktype=task_type,
                log=log,
                filename=item.get("filename"),
                marks=_load_marks_list([did])[0],
                task_desc=_load_task_desc(did),
                upload=False,
            )
            output_dir = result.get("outputDir")
            if not output_dir:
                raise FatalError(f"转换没有产出目录（数据 {_dataset_desc(item)}）")
            # 转换产物在临时目录里，等全部转完再统一处理（不进 MinIO）；
            # 源 mcap 缓存目录与这里是两个独立目录，这里删不到它的缓存
            produced.append({"datalistId": did, "outputDir": output_dir})
            log.info(f"数据 {_dataset_desc(item)} 转换完成")

        bucket = items[0].get("bucket")
        if len(produced) == 1:
            only = produced[0]
            log.info(f"只有一个数据，直接打包上传：{only['outputDir']}")
            uploaded = _upload_tarball(bucket, items[0].get("objectKey"),
                                       only["outputDir"], subname)
            return {
                "objectKey": uploaded["objectKey"],
                "items": [{"datalistId": only["datalistId"],
                           "objectKey": uploaded["objectKey"]}],
            }

        if int(task_type) != int(TaskType.LEROBOT):
            raise FatalError(
                f"HDF5 不支持合并，一次导出了 {len(items)} 个数据（{names}）；"
                f"请一次只导出一个数据"
            )

        merged_dir = work_root / "merged"
        try:
            LeRobotMergerV21(log).merge_datasets(
                dataset_paths=[str(p["outputDir"]) for p in produced],
                output_path=str(merged_dir),
                overwrite=True,
            )
        except Exception as e:
            # 合并器日志里打印的是每个数据的解压目录名；这里补一层「哪几个数据」，
            # 失败信息直接能定位到数据
            raise FatalError(f"合并失败（输入：{names}）：{e}") from e

        log.info(f"合并完成，开始上传：{merged_dir}")
        uploaded = _upload_tarball(bucket, items[0].get("objectKey"),
                                   merged_dir, "merged")
        log.info(f"已上传合并结果：{bucket}/{uploaded['objectKey']}")
        return {
            "objectKey": uploaded["objectKey"],
            "items": [{"datalistId": p["datalistId"], "objectKey": uploaded["objectKey"]}
                      for p in produced],
        }
    finally:
        shutil.rmtree(work_root, ignore_errors=True)


# ---------------------------------------------------------------- Job
class BatchJob(Job):
    """一次导出多个数据：逐个转换，多个时合并，产物只有一个 tar.gz。"""
    job_type = JobType.BATCH
    max_running = 3
    lease_seconds = 3600 * 12

    def run(self, job, log):
        params = job.get("jobParams") or {}
        items = params.get("batchItems") or []
        if not items:
            raise FatalError("任务参数缺少 batchItems（要导出的数据列表）")

        task_type = int(params.get("taskType") or int(TaskType.LEROBOT))
        names = "、".join(_dataset_desc(i) for i in items)
        try:
            result = export_batch(items, task_type, log)
        except (SoftError, FatalError):
            raise
        except FileNotFoundError as e:
            raise SoftError(f"源文件不存在（导出数据：{names}）：{e}") from e
        except ValueError as e:
            raise FatalError(f"导出失败（数据：{names}）：{e}") from e
        except Exception as e:
            raise SoftError(f"导出异常（数据：{names}）：{type(e).__name__}: {e}") from e

        log.info(f"导出完成，产物：{params.get('bucket')}/{result['objectKey']}")
        # 各数据「这次用的是哪份产物」：单数据就是 artifactObjectKey，
        # 多数据（合并结果）各源都指向同一份，导出页据此判断结果是否过期
        used = {i.get("datalistId"): result["objectKey"] for i in items}
        if len(items) == 1:
            return {"objectKey": result["objectKey"], "sourceObjectKeys": used}
        return {"objectKey": result["objectKey"],
                "sourceObjectKeys": used,
                "batchArtifacts": used}
