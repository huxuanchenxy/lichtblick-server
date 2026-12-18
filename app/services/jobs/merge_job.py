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
import shutil
import tarfile
import tempfile
from pathlib import Path

from app.constants import JobType
from app.converter.lerobot_merge import LeRobotMergerV21
from app.services.jobs.base import FatalError, Job, SoftError
from app.services.jobs.normalize_job import _client, _upload_tarball


# ---------------------------------------------------------------- MinIO
def _download_dataset(bucket: str, object_key: str) -> Path:
    """下载并解压单个 LeRobot 数据集 tar.gz，返回解压目录。

    每次合并都下载到独立临时目录（由 MergeJob 统一清理），不做跨任务缓存：
    合并是低频操作，目录里是成千上万个小文件，缓存收益不足以抵消磁盘占用。
    """
    work_dir = Path(tempfile.mkdtemp(prefix="merge_src_"))
    local_tar = work_dir / "dataset.tar.gz"
    try:
        _client().fget_object(bucket, object_key, str(local_tar))
        extract_to = work_dir / "dataset"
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
    """entries: [{"bucket","objectKey","datalistId"}]，返回 {"objectKey"}。"""
    if len(entries) < 2:
        raise FatalError(f"合并至少需要两个数据集，当前 {len(entries)} 个")

    local_dirs = []
    try:
        log.info("合并文件：")
        for item in entries:
            bucket, object_key = item.get("bucket"), item.get("objectKey")
            if not bucket or not object_key:
                raise FatalError(f"合并输入缺少 bucket / objectKey：{item}")
            path = _download_dataset(bucket, object_key)
            local_dirs.append(path)
            log.info(f"fileId:{item.get('datalistId')} -> 原始:{object_key} -> 缓存{path}")

        output_dir = Path(tempfile.mkdtemp(prefix="merge_out_")) / "dataset"
        LeRobotMergerV21(log).merge_datasets(
            dataset_paths=[str(p) for p in local_dirs],
            output_path=str(output_dir),
            overwrite=True,
        )

        first = entries[0]
        log.info(f"开始上传：{output_dir}")
        # 产物名沿用源数据集目录规则，subname=merged
        result = _upload_tarball(first["bucket"], first["objectKey"], output_dir, "merged")
        shutil.rmtree(output_dir.parent, ignore_errors=True)
        log.info(f"已上传合并结果：{first['bucket']}/{result['objectKey']}")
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
        except FileNotFoundError as e:
            raise SoftError(f"源文件不存在：{e}") from e
        except (SoftError, FatalError):
            raise
        except Exception as e:
            # 格式不一致等问题属于数据本身的问题，重试也没用
            raise FatalError(f"合并失败：{e}") from e
