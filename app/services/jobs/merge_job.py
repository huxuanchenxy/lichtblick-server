# -*- coding: utf-8 -*-
"""多个 LeRobot 数据集合并 Job（自带完整调用链）。

  MergeJob.run
    -> _load_sources   把 jobParams.sources 里的 (bucket, objectKey) 逐个下载解压
                       （缓存键含 etag/size，同名重传不会命中旧缓存）
    -> LeRobotMergerV21.merge_datasets
                       合并 meta/info/tasks/episodes 索引与 data、videos 数据
    -> _upload_tarball 打 tar.gz 传回 MinIO；下载链接由 /other/jobs 现签

一条 merge 对应多个输入数据集，t_shujujob 一行只能挂一个 mdDatalistId，
所以约定：
  mdDatalistId  取第一个源数据集（前端「按数据查任务」能看到这条合并）
  jobParams.sources  [{"datalistId","bucket","objectKey"}]，完整输入列表
  jobParams.bucket   产物上传的桶（取第一个源的桶）
去重维度 = (第一个 datalistId, "merge", 源 datalistId 排序拼接)，
所以同一组数据重复合并是幂等的，换一组数据会得到新的 jobId。

只做业务：不写 t_shujujob 状态、不写 t_rizhi、不写老的 t_shujuhebingrenwu。
"""
import re
import shutil
import tarfile
import tempfile
from pathlib import Path

from app.constants import JobType
from app.converter.lerobot_merge import LeRobotMergerV21
from app.services.jobs.base import FatalError, Job, SoftError
from app.services.jobs.normalize_job import _client, _upload_tarball
from app.utils.dataset_label import dataset_desc as _dataset_desc
from app.utils.dataset_label import dataset_label as _dataset_label


# ---------------------------------------------------------------- MinIO
def _safe_dirname(name: str) -> str:
    """把数据名变成合法的目录名：去掉路径分隔符和 Windows 非法字符。

    日志里打印的是原文件名，这里只影响磁盘目录，不改变可读性。
    """
    cleaned = re.sub(r'[\\/:*?"<>|]', "_", name).strip(" .")
    return (cleaned or "dataset")[:80]


def _dir_name(item: dict) -> str:
    """解压目录名：名称@短id，既可读又不会重名。

    用 @ 分隔而不是下划线：文件名里本来就可能有下划线（episode_000001），
    @ 在文件名里不常见，读日志时一眼能看出后半段是 id。
    """
    label = _safe_dirname(_dataset_label(item))
    datalist_id = str(item.get("datalistId") or "")
    if datalist_id and datalist_id not in label:
        # 同名的两个数据（不同 datalistId）目录不会撞，合并器日志里也能区分
        return f"{label}@{datalist_id[-8:]}"
    return label


def _download_dataset(bucket: str, object_key: str, dir_name: str = "") -> Path:
    """下载并解压单个 LeRobot 数据集 tar.gz，返回解压目录。

    每次合并都下载到独立临时目录（由 MergeJob 统一清理），不做跨任务缓存：
    合并是低频操作，目录里是成千上万个小文件，缓存收益不足以抵消磁盘占用。
    解压目录名用「文件名_短id」，合并器日志里靠它显示是哪个数据。
    """
    work_dir = Path(tempfile.mkdtemp(prefix="merge_src_"))
    local_tar = work_dir / "dataset.tar.gz"
    try:
        _client().fget_object(bucket, object_key, str(local_tar))
        # 目录名会被 LeRobotMergerV21 用 path.name 打印，必须带上数据标识
        extract_to = work_dir / (dir_name or "dataset")
        extract_to.mkdir(parents=True, exist_ok=True)
        with tarfile.open(local_tar, "r:gz") as tar:
            tar.extractall(path=extract_to)
    except Exception as e:
        shutil.rmtree(work_dir, ignore_errors=True)
        if "NoSuchKey" in str(e) or "Not Found" in str(e):
            raise FileNotFoundError(f"{bucket}/{object_key}") from e
        raise
    finally:
        local_tar.unlink(missing_ok=True)
    return extract_to


def merge_datasets(entries, log) -> dict:
    """entries: [{"bucket","objectKey","datalistId","filename"}]，返回 {"objectKey"}。"""
    if len(entries) < 2:
        raise FatalError(f"合并至少需要两个数据集，当前 {len(entries)} 个")

    local_dirs = []
    try:
        log.info(f"合并文件（共 {len(entries)} 个）：")
        for item in entries:
            bucket, object_key = item.get("bucket"), item.get("objectKey")
            desc = _dataset_desc(item)
            if not bucket or not object_key:
                raise FatalError(f"合并输入缺少 bucket / objectKey：数据 {desc}，{item}")
            try:
                path = _download_dataset(bucket, object_key, _dir_name(item))
            except FileNotFoundError as e:
                raise SoftError(f"合并输入不存在：数据 {desc}，{bucket}/{object_key}") from e
            local_dirs.append(path)
            log.info(f"  数据 {desc} -> {bucket}/{object_key}")

        output_dir = Path(tempfile.mkdtemp(prefix="merge_out_")) / "dataset"
        # 合并器抛出的异常信息里已带数据名（解压目录名是「文件名_短id」），
        # 这里补一层「合并哪几个数据」的上下文，便于直接定位。
        try:
            LeRobotMergerV21(log).merge_datasets(
                dataset_paths=[str(p) for p in local_dirs],
                output_path=str(output_dir),
                overwrite=True,
            )
        except Exception as e:
            names = "、".join(_dataset_desc(item) for item in entries)
            raise FatalError(f"合并失败（输入：{names}）：{e}") from e

        first = entries[0]
        log.info(f"开始上传：{output_dir}")
        # 产物名沿用源数据集目录规则，subname=merged
        result = _upload_tarball(first["bucket"], first["objectKey"], output_dir, "merged")
        shutil.rmtree(output_dir.parent, ignore_errors=True)
        log.info(f"已上传合并结果：{first['bucket']}/{result['objectKey']}")
        # 记下「每个源用的是哪版产物」，导出页靠它判断这条合并是否已过期：
        # 某源后来重新导出、产物变了，旧合并结果就和新数据对不上了
        result["sourceObjectKeys"] = {item["datalistId"]: item["objectKey"]
                                      for item in entries if item.get("datalistId")}
        return result
    finally:
        for path in local_dirs:
            shutil.rmtree(path.parent, ignore_errors=True)


# ---------------------------------------------------------------- Job
class MergeJob(Job):
    """多个 LeRobot 数据集 -> 一个 LeRobot 数据集，返回 {"objectKey"}。"""
    job_type = JobType.MERGE
    max_running = 1
    lease_seconds = 3600 * 3

    def run(self, job, log):
        params = job.get("jobParams") or {}
        entries = params.get("sources") or []
        if not entries:
            raise FatalError("任务参数缺少 sources（合并输入列表）")

        try:
            return merge_datasets(entries, log)
        except (SoftError, FatalError):
            # merge_datasets 抛出的信息已带数据标识，原样上抛
            raise
        except Exception as e:
            # 未覆盖到的异常（磁盘、权限等），补上输入列表再报
            names = "、".join(_dataset_desc(item) for item in entries)
            raise FatalError(f"合并失败（输入：{names}）：{e}") from e
