# -*- coding: utf-8 -*-
"""统一任务调度器：只认 t_shujujob。

循环：
  reclaim_expired()            -> 租约到期的处理中任务放回待处理
  for each Job in registry:
      count_running < max_running
      claim(jobType, slots)    -> 原子认领（含依赖检查）
      run / succeed / fail
      同批 convert 全部成功后自动建 merge（_maybe_merge_batch）
  t_rizhi 统一落日志

并发：同一进程内用 _tick_lock 互斥（schedule 线程 + 上传后的 fast path）。
跨实例：靠 t_shujujob.leaseUntil 防重复消费；长任务在执行期间由 heartbeat 线程续租。
"""
import logging
import threading
import time

import schedule

from app.repos.job_repo import JobRepo
from app.repos.other_repo import OtherRepo
from app.constants import JobType
from app.services.jobs import JobRegistry
from app.services.jobs.base import FatalError, Job, SoftError, worker_id
from app.utils.memory_log import MemoryLog

logger = logging.getLogger(__name__)

_tick_lock = threading.Lock()
repo_job = JobRepo()
repo_other = OtherRepo()


def _max_concurrent_override(app, job_type: str, default: int) -> int:
    overrides = app.config.get('JOB_MAX_RUNNING') or {}
    return int(overrides.get(job_type, default))


def _run_one(job_impl: Job, row: dict) -> None:
    log = MemoryLog()
    job_id = row["jobId"]
    datalist_id = row["mdDatalistId"]
    log.info(f"开始任务 {row['jobType']}：{job_id}（文件 {datalist_id}）")

    # 长任务（convert 可能几小时）执行期间定期续租，避免被别的实例当掉线回收
    stop_beat = threading.Event()

    def _beat():
        interval = max(int(job_impl.lease_seconds) // 3, 30)
        while not stop_beat.wait(interval):
            try:
                repo_job.heartbeat(job_id, job_impl.lease_seconds)
            except Exception as e:
                logger.warning(f"任务续租失败 {job_id}: {e}")

    beater = threading.Thread(target=_beat, daemon=True, name=f"job-heartbeat-{job_id[-6:]}")
    beater.start()

    result = None
    failed = False
    try:
        job_impl.before(row, log)
        result = job_impl.run(row, log)
        job_impl.after(row, log)
    except SoftError as e:
        log.info(f"任务可重试失败：{e}")
        repo_job.fail(job_id, str(e), retryable=True)
        failed = True
    except FatalError as e:
        log.info(f"任务不可重试失败：{e}")
        repo_job.fail(job_id, str(e), retryable=False)
        failed = True
    except Exception as e:  # 未预期异常按可重试处理，交给 maxRetry 兜底
        logger.exception(f"任务异常 {job_id}")
        log.info(f"任务异常：{e}")
        repo_job.fail(job_id, str(e), retryable=True)
        failed = True
    else:
        next_id = repo_job.succeed(job_id, result if isinstance(result, dict) else None)
        log.info(f"任务成功：{job_id}" + (f"，已解锁下一环 {next_id}" if next_id else ""))
    finally:
        stop_beat.set()
        try:
            repo_other.insert_log(datalist_id, log.get_logs())
        except Exception as e:
            logger.warning(f"写任务日志失败 {job_id}: {e}")

    # 同一批 convert（一次请求传多个数据）全成功后自动建 merge
    if row["jobType"] == JobType.CONVERT:
        _maybe_merge_batch(row, log, failed)


def _maybe_merge_batch(row: dict, log: MemoryLog, failed: bool) -> None:
    """convert 结束时检查批次：全部成功才建 merge。

    放在调度器的单次 tick 里执行，不额外开线程；失败只记日志，
    不影响已成功的 convert（merge 也可以稍后手动补建）。
    """
    batch_id = (row.get("jobParams") or {}).get("batchId")
    if not batch_id:
        return
    try:
        from app.services.dispatcher import Dispatcher

        if failed:
            log.info(f"批次 {batch_id} 内有 convert 失败，不自动合并")
            return
        merge = Dispatcher().maybe_dispatch_merge(batch_id, commit=True)
        if merge:
            log.info(f"批次 {batch_id} 全部转换完成，已建合并任务 {merge['jobId']}")
        else:
            log.info(f"批次 {batch_id} 还有未完成的 convert，暂不合并")
    except Exception as e:
        logger.exception(f"批次 {batch_id} 自动合并检查失败")
        log.info(f"自动合并检查失败：{e}")


def tick(app) -> int:
    """跑一轮调度，返回本轮执行的任务数。"""
    if not _tick_lock.acquire(blocking=False):
        logger.info("调度器已在运行，跳过本轮")
        return 0
    try:
        with app.app_context():
            reclaimed = repo_job.reclaim_expired()
            if reclaimed:
                logger.info(f"回收 {reclaimed} 个租约到期的任务")

            executed = 0
            worker = worker_id()
            for job_type, job_impl in JobRegistry.all().items():
                limit = _max_concurrent_override(app, job_type, job_impl.max_running)
                running = repo_job.count_running(job_type)
                slots = max(limit - running, 0)
                if slots <= 0:
                    continue
                for row in repo_job.claim(job_type, slots, job_impl.lease_seconds, worker):
                    _run_one(job_impl, row)
                    executed += 1
            return executed
    finally:
        _tick_lock.release()


def tick_async(app) -> None:
    """上传入库后立即触发一轮（不阻塞 HTTP 响应）。"""
    def _target():
        try:
            tick(app)
        except Exception:
            logger.exception("fast path tick 失败")
    threading.Thread(target=_target, daemon=True, name="job-tick-fastpath").start()


def dispatch_async(app, datalist_id, filename, base_params, created_by=None) -> None:
    """先入库、后建任务：t_datalist 已提交后，由后台线程建任务链并立即跑一轮。

    与 tick_async 的区别是它自己开 app_context（其它线程没有请求上下文），
    所以 JobRepo 也在 app_context 里现建：模块级的 repo_job 只在 tick 的上下文中可用，
    新线程里直接复用会因为拿不到 db.session 而失败。
    """
    def _target():
        try:
            with app.app_context():
                from app.services.dispatcher import Dispatcher

                chain = Dispatcher().dispatch(
                    datalist_id=datalist_id,
                    filename=filename,
                    base_params=base_params,
                    commit=True,
                )
                logger.info(f"文件 {datalist_id} 异步分派任务：{[c['jobType'] for c in chain]}")
                
                if chain:
                    tick(app)
        except Exception:
            logger.exception(f"异步分派任务失败：{datalist_id}")
    threading.Thread(target=_target, daemon=True, name="job-dispatch").start()


def run(app):
    period = app.config.get('TASK_PERIOD', 60)
    schedule.every(period).seconds.do(tick, app)

    logger.info(f"统一任务调度已启动，每 {period} 秒运行一次")
    while True:
        schedule.run_pending()
        time.sleep(1)


def start_schedule(app):
    t = threading.Thread(target=run, args=(app,), daemon=True, name="job-scheduler")
    t.start()
