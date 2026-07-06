修改数据库连接：
app/__init__.py

修改定时任务间隔：
app/schedule/convert_task.py
schedule.every(1).minutes.do(run_convert_task)


docker compose build
docker compose up -d