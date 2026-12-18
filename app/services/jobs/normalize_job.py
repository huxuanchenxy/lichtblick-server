# -*- coding: utf-8 -*-
""".bag → .mcap 规范化 Job（自带完整调用链）。

  NormalizeJob.run
    -> _download          从 MinIO 拉到本地缓存（md5(bucket/key/etag/size) 分目录，同名重传不会命中旧缓存）
    -> to_mcap            调 bag2mcap 可执行文件把 .bag 转成 .mcap
    -> _upload_raw        把产物传回同一 bucket

只做业务：不写 t_shujujob 状态、不写 t_rizhi；失败抛 SoftError / FatalError。
quality_job / convert_job 复用本模块的 _download / to_mcap / _upload_raw。
"""
import hashlib
import json
import platform
import shutil
import subprocess
import tarfile
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from app.constants import JobType
from app.services.jobs.base import FatalError, Job, SoftError

CACHE_DIR = "./cache"


# ---------------------------------------------------------------- MinIO
# 直接用 app.extensions 里已初始化的 flask_minio 客户端，与老流程同一个连接配置。
def _client():
    from app.extensions import minio_client

    return minio_client


def _download(bucket: str, object_key: str) -> Path:
    """缓存下载单个对象，返回本地路径。

    缓存键 = md5(bucket/key/etag/size)，etag 由对象内容决定，所以同名重传
    （内容不同）不会命中旧缓存；找不到对象时抛 FileNotFoundError。
    """
    try:
        stat = _client().stat_object(bucket, object_key)
    except Exception as e:
        if "NoSuchKey" in str(e) or "Not Found" in str(e):
            raise FileNotFoundError(f"{bucket}/{object_key}") from e
        raise
    etag = (stat.etag or "").strip('"')
    cache_key = hashlib.md5(f"{bucket}/{object_key}/{etag}/{stat.size}".encode()).hexdigest()
    local = Path(CACHE_DIR) / cache_key / Path(object_key).name
    if local.exists():
        return local
    local.parent.mkdir(parents=True, exist_ok=True)
    _client().fget_object(bucket, object_key, str(local))
    return local


def _upload_raw(bucket: str, object_key: str, local_path) -> str:
    """上传单个文件（不压缩），返回对象名。"""
    object_key = str(object_key).replace("\\", "/")
    _client().fput_object(bucket, object_key, str(local_path))
    return object_key


def _presigned_url(bucket: str, object_key: str, days: int = 7) -> str:
    return _client().presigned_get_object(bucket, object_key, expires=timedelta(days=days))


def _upload_tarball(bucket: str, object_name: str, output_dir, subname: str) -> dict:
    """把目录打成 .tar.gz 上传，返回 {"objectKey"}。

    不再带预签名 URL（会过期），下载链接由 /other/jobs 每次查询时现签。
    """
    output_dir = Path(output_dir)
    tar_path = Path(str(output_dir) + ".tar.gz")
    with tarfile.open(tar_path, "w:gz") as tar:
        for full in sorted(output_dir.rglob("*")):
            if full.is_file():
                tar.add(full, arcname=str(full.relative_to(output_dir)))

    parent = Path(object_name).parent.as_posix()
    now = datetime.now().strftime("%Y%m%d_%H%M%S")
    new_object_name = f"{parent}/{Path(object_name).stem}-{subname}-{now}.tar.gz"
    _upload_raw(bucket, new_object_name, tar_path)
    return {"objectKey": new_object_name}


# ---------------------------------------------------------------- bag2mcap
def _mcap_exe() -> str:
    machine = platform.machine().lower()
    if machine in ("amd64", "x86_64", "x64"):
        arch = "x86_64"
    elif machine in ("i386", "i486", "i586", "i686"):
        arch = "x86_32"
    elif machine in ("arm64", "aarch64"):
        arch = "arm64"
    else:
        arch = machine

    system = platform.system()
    if system == "Windows" and arch == "x86_64":
        exe = "mcap-windows-amd64.exe"
    elif system == "Linux" and arch == "x86_64":
        exe = "mcap-linux-amd64"
    else:
        raise RuntimeError(f"不支持的操作系统: {system}-{arch}")
    return f"bag2mcap/{exe}"


def to_mcap(src_path, out_path=None) -> Path:
    """.bag → .mcap；非 .bag 原样返回。输出路径由调用方指定，失败抛 RuntimeError。"""
    src = Path(src_path)
    if src.suffix.lower() != ".bag":
        return src

    out = Path(out_path) if out_path else src.with_suffix(".mcap")
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        result = subprocess.run([_mcap_exe(), "convert", str(src), str(out)])
    except OSError as e:  # 可执行文件缺失等 → 换台机器可能就好了
        raise SoftError(f"bag2mcap 无法执行：{e}") from e
    if result.returncode != 0:
        raise FatalError(f"bag 转 mcap 失败，错误码: {result.returncode}")
    return out


# ---------------------------------------------------------------- Job
class NormalizeJob(Job):
    """.bag -> .mcap，上传回同一 bucket，返回 {"mcapObjectKey": ...}。"""
    job_type = JobType.NORMALIZE
    max_running = 2
    lease_seconds = 3600

    def run(self, job, log):
        params = job.get("jobParams") or {}
        bucket = params.get("bucket")
        object_key = params.get("objectKey")
        if not bucket or not object_key:
            raise FatalError("任务参数缺少 bucket / objectKey")

        log.info(f"下载 {bucket}/{object_key}")
        try:
            local = _download(bucket, object_key)
        except FileNotFoundError as e:
            raise SoftError(f"源文件不存在：{e}") from e

        if local.suffix.lower() != ".bag":
            log.info(f"非 .bag，无需 normalize：{object_key}")
            return {"mcapObjectKey": object_key}

        out_dir = Path(tempfile.mkdtemp(prefix="normalize_"))
        try:
            mcap_path = to_mcap(local, out_dir / (local.stem + ".mcap"))
            parent = Path(object_key).parent.as_posix()
            new_key = f"{parent}/{mcap_path.name}" if parent not in ("", ".") else mcap_path.name
            _upload_raw(bucket, new_key, mcap_path)
            size = mcap_path.stat().st_size
            log.info(f"normalize 完成：{bucket}/{new_key}（{size} 字节）")
            return {"mcapObjectKey": new_key, "mcapSize": size}
        finally:
            shutil.rmtree(out_dir, ignore_errors=True)
