# -*- coding: utf-8 -*-
"""统一任务调度器：只认 t_shujujob。

循环：
  reclaim_expired()            -> 租约到期的处理中任务放回待处理
  for each Job in registry:
      slots = 上限 - (本地在跑 + 库里处理中)
      claim(jobType, slots)    -> 原子认领（含依赖检查）
      交给工作线程执行（每个任务一个线程）
      run / succeed / fail
  t_rizhi 统一落日志

并发模型：
  认领（claim）始终在 tick 线程里串行执行 —— 「先数再领」不是原子的，
  并发认领会超领；认领本身只是几条 SQL，串行不影响吞吐。
  执行则每个任务一个独立线程，线程里自建 app_context（SQLAlchemy session
  是线程绑定的，不能复用 tick 的 session）。
  第 n 轮 tick 开始时顺便回收已结束的线程，避免线程对象堆积。

  每种 jobType 的上限 = JOB_MAX_RUNNING[jobType] 配置值，未配置用 Job.max_running。
  「本地在跑」由 _running 计数，功能是让 tick 立即知道空出多少槽；
  「库里处理中」兜住别的进程/实例占用的槽，两者取大，避免超领。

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
from app.utils.dataset_label import dataset_desc
from app.utils.memory_log import MemoryLog

logger = logging.getLogger(__name__)

_tick_lock = threading.Lock()
# 注意：不要在模块级实例化 Repo。Repo 不持有 session（db.session 是 current_app 作用域的），
# 但模块级实例会让「哪个进程/哪次导入的单例」这种隐性问题很难排查。
# 每次用都现建，代价是一个空对象。

# 本地正在执行的任务：jobId -> 工作线程。只在 _tick_lock 内读写。
_running: dict[str, threading.Thread] = {}
_running_lock = threading.Lock()


def _max_concurrent_override(app, job_type: str, default: int) -> int:
    overrides = app.config.get('JOB_MAX_RUNNING') or {}
    return int(overrides.get(job_type, default))


def _running_count(job_type: str) -> int:
    """本地正在跑、且属于该 jobType 的任务数。"""
    with _running_lock:
        return sum(1 for t in _running.values() if getattr(t, "_job_type", None) == job_type)


def _reap_finished() -> None:
    """回收已经结束的线程对象（不 join，避免阻塞 tick）。"""
    with _running_lock:
        for job_id, t in list(_running.items()):
            if not t.is_alive():
                _running.pop(job_id, None)
                logger.info(f"工作线程结束：{job_id}")


def _start_worker(app, job_impl: Job, row: dict) -> None:
    """为一个已认领的任务起独立线程执行。"""
    job_id = row["jobId"]
    job_type = row["jobType"]

    def _target():
        try:
            with app.app_context():
                _run_one(job_impl, row)
        except Exception:
            # _run_one 内部已兜住业务异常，这里只兜 session/上下文层面的意外
            logger.exception(f"任务工作线程异常：{job_id}")
        finally:
            with _running_lock:
                _running.pop(job_id, None)

    thread = threading.Thread(target=_target, daemon=True, name=f"job-{job_type}-{job_id[-6:]}")
    # 给线程挂上类型标记，_running_count 靠它统计（不污染线程本身的状态）
    thread._job_type = job_type
    with _running_lock:
        _running[job_id] = thread
    thread.start()



def _run_one(job_impl: Job, row: dict) -> None:
    log = MemoryLog()
    repo_job = JobRepo()
    repo_other = OtherRepo()
    job_id = row["jobId"]
    datalist_id = row["mdDatalistId"]
    # 日志里带文件名，只看 uuid 分不清是哪条数据。
    # 一次导出多个数据时 jobParams 里有 batchItems，日志里列全并标明共几个。
    # 日志关联的 datalistId 仍取行上的 mdDatalistId（t_rizhi.c_datalistId 是单值），
    # 多数据导出的完整清单写在 c_contents 里。
    params = row.get("jobParams") or {}
    if row.get("jobType") == JobType.BATCH and len(params.get("batchItems") or []) > 1:
        items = params["batchItems"]
        dataset = "、".join(dataset_desc(i) for i in items)
        dataset = f"{len(items)} 个数据导出：{dataset}"
    else:
        dataset = dataset_desc({"objectKey": params.get("mcapObjectKey")
                                or params.get("objectKey"),
                                "filename": params.get("filename"),
                                "datalistId": datalist_id})
    log.info(f"开始任务 {row['jobType']}：{job_id}（数据 {dataset}）")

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
    try:
        job_impl.before(row, log)
        result = job_impl.run(row, log)
        job_impl.after(row, log)
    except SoftError as e:
        log.info(f"任务可重试失败（{row['jobType']}，数据 {dataset}）：{e}")
        repo_job.fail(job_id, str(e), retryable=True)
    except FatalError as e:
        log.info(f"任务不可重试失败（{row['jobType']}，数据 {dataset}）：{e}")
        repo_job.fail(job_id, str(e), retryable=False)
    except Exception as e:  # 未预期异常按可重试处理，交给 maxRetry 兜底
        logger.exception(f"任务异常 {job_id}")
        log.info(f"任务异常（{row['jobType']}，数据 {dataset}，{type(e).__name__}）：{e}")
        repo_job.fail(job_id, f"{type(e).__name__}: {e}", retryable=True)
    else:
        next_id = repo_job.succeed(job_id, result if isinstance(result, dict) else None)
        log.info(f"任务成功：{job_id}" + (f"，已解锁下一环 {next_id}" if next_id else ""))
    finally:
        stop_beat.set()
        try:
            repo_other.insert_log(datalist_id, log.get_logs(), jobId=job_id)
        except Exception as e:
            logger.warning(f"写任务日志失败 {job_id}: {e}")


def tick(app) -> int:
    """跑一轮调度：认领可执行任务并交给工作线程。返回本轮认领的任务数。"""
    if not _tick_lock.acquire(blocking=False):
        logger.info("调度器已在运行，跳过本轮")
        return 0
    try:
        with app.app_context():
            repo_job = JobRepo()
            _reap_finished()

            reclaimed = repo_job.reclaim_expired()
            if reclaimed:
                logger.info(f"回收 {reclaimed} 个租约到期的任务")

            executed = 0
            worker = worker_id()
            for job_type, job_impl in JobRegistry.all().items():
                limit = _max_concurrent_override(app, job_type, job_impl.max_running)
                # 本地在跑的任务还没写回库前也算占用，否则同一轮会超领
                local = _running_count(job_type)
                db_running = repo_job.count_running(job_type)
                slots = max(limit - max(local, db_running), 0)
                if slots <= 0:
                    continue
                for row in repo_job.claim(job_type, slots, job_impl.lease_seconds, worker):
                    _start_worker(app, job_impl, row)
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

    与 tick_async 的区别是它自己开 app_context（其它线程没有请求上下文）。
    这里的 DB 操作全在 app_context 内现建 Repo（不依赖模块级实例）。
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
