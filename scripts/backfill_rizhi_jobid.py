# -*- coding: utf-8 -*-
"""回填 t_rizhi.c_jobId：从历史日志里抽出任务 id。

用法（在项目根目录）：
    .\\.venv\\Scripts\\python.exe scripts\\backfill_rizhi_jobid.py            # 预览
    .\\.venv\\Scripts\\python.exe scripts\\backfill_rizhi_jobid.py --apply    # 执行

为什么用 Python 而不是纯 SQL：
  日志存在 c_rizhineirong 里是 JSON 数组文本，中文被转义成 \\uXXXX，
  用中文 LIKE 匹配会 0 命中；REGEXP_SUBSTR 在部分 MySQL 版本对量词
  （{32}）返回不完整，实测只取到 20 位 hex。Python 的 re 结果稳定。

规则：
  每条任务日志首行形如
    [2026-12-24 15:59:43] [INFO] 开始任务 merge：0001018-246e...（数据 ...）
  jobId = 0001018- + uuid4().hex，共 40 字符。
  只补 c_jobId 为空的记录，不覆盖已经按任务写入的值。

  注意同一个 jobId 可能重跑过（重新导出复用同一条 convert 任务、
  失败后重试同一个 merge），会有多行日志各自的 jobId 相同，属正常。
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app import create_app  # noqa: E402
from app.extensions import db  # noqa: E402

# jobId = "0001018-" + 32 位小写 hex，共 40 字符
JOB_ID_RE = re.compile(r"0001018-[0-9a-f]{32}")


def main(apply: bool) -> None:
    app = create_app()
    with app.app_context():
        # 1. 先修已知的截断值：长度不是 40 但不是 NULL 的，按日志重抽
        short_rows = db.session.execute(text(
            "SELECT rizhiId, c_jobId, c_rizhineirong FROM t_rizhi "
            "WHERE c_jobId IS NOT NULL AND CHAR_LENGTH(c_jobId) <> 40"
        )).fetchall()
        fixed = [(rid, JOB_ID_RE.search(content or "")) for rid, _, content in short_rows]
        fixed = [(rid, m.group(0)) for rid, m in fixed if m]
        print(f"长度异常的 c_jobId：{len(short_rows)} 条，可从日志修复 {len(fixed)} 条")
        for rid, job_id in fixed:
            print(f"  修正 {rid} -> {job_id}")

        # 2. 空的按日志补
        rows = db.session.execute(text(
            "SELECT rizhiId, CreatedOn, c_rizhineirong FROM t_rizhi "
            "WHERE c_jobId IS NULL ORDER BY CreatedOn DESC"
        )).fetchall()
        print(f"\nc_jobId 为空的日志：{len(rows)} 条")
        planned = []
        for rizhi_id, created_on, content in rows:
            m = JOB_ID_RE.search(content or "")
            if not m:
                print(f"  跳过 {rizhi_id} {created_on}：日志里没有 jobId")
                continue
            planned.append((rizhi_id, m.group(0)))
            print(f"  {rizhi_id} {created_on} -> {m.group(0)}")

        total = len(fixed) + len(planned)
        if not apply:
            print(f"\n预览模式，未写入。确认无误后加 --apply 执行（共更新 {total} 条）。")
            return

        for rizhi_id, job_id in fixed:
            db.session.execute(text("UPDATE t_rizhi SET c_jobId = :j WHERE rizhiId = :r"),
                               {"j": job_id, "r": rizhi_id})
        for rizhi_id, job_id in planned:
            db.session.execute(
                text("UPDATE t_rizhi SET c_jobId = :j WHERE rizhiId = :r AND c_jobId IS NULL"),
                {"j": job_id, "r": rizhi_id},
            )
        db.session.commit()
        print(f"\n已更新 {total} 条。")

        bad = db.session.execute(text(
            "SELECT COUNT(*) FROM t_rizhi WHERE c_jobId IS NOT NULL AND CHAR_LENGTH(c_jobId) <> 40"
        )).scalar()
        left = db.session.execute(text("SELECT COUNT(*) FROM t_rizhi WHERE c_jobId IS NULL")).scalar()
        print(f"长度异常：{bad} 条；仍为空：{left} 条（历史质检/旧转换，属正常）")


if __name__ == "__main__":
    main("--apply" in sys.argv)
