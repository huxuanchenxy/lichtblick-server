# -*- coding: utf-8 -*-
"""只跑统一任务调度（t_shujujob）的后台进程。

用途：开发时前端页面经常要重启 lichtblick-server，而 convert 一次可能跑几分钟，
重启主服务会把跑一半的任务卡在 status=2（要等租约过期才回收）。
这个进程只做「认领 -> 执行 -> 回写」，不注册任何 HTTP 路由，也不占用 5000，
可以长期开着；主服务重启多少次都不影响正在跑的转换。

与主服务共用：
  - app.config（config.ini 里的数据库、MinIO、[TASK] 并发上限）
  - app.schedule.job_scheduler 的 tick / 线程池 / 租约
  - t_shujujob（认领是原子 UPDATE，两个进程同时跑也不会抢到同一条）

用法：
  .\\.venv\\Scripts\\python.exe worker.py
  默认工作目录必须是项目根（config.ini 是相对路径读取的）。
"""
import logging
import signal
import threading
import time

from app import create_app
from app.schedule.job_scheduler import tick

logger = logging.getLogger(__name__)


def main():
    app = create_app()
    # create_app 会顺手拉起主服务里的调度线程，这里只要自己这一份：
    # 显式再 tick 一遍是幂等的（认领有锁 + 原子 UPDATE），线程重复也不会跑同一个任务。
    period = app.config.get('TASK_PERIOD', 60)
    stop = threading.Event()

    def _on_signal(signum, _frame):
        logger.info(f"收到信号 {signum}，准备退出（正在跑的任务会跑完）")
        stop.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _on_signal)
        except ValueError:
            pass  # 非主线程里注册不了，忽略

    logger.info(f"worker 启动：每 {period} 秒检查一次队列")
    while not stop.is_set():
        try:
            n = tick(app)
            if n:
                logger.info(f"本轮认领 {n} 条任务")
        except Exception as e:
            # 一轮失败不能让进程退出：数据库抖动、MinIO 超时都只影响本轮
            logger.exception(f"tick 失败：{e}")
        stop.wait(period)

    logger.info("worker 已退出")


if __name__ == '__main__':
    main()
