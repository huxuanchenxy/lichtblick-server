修改数据库连接：
app/__init__.py

修改定时任务间隔（调度器 + 并发上限）：
config.ini 的 [TASK] 段（period / batch / normalize / info / quality）


docker compose build
docker compose up -d

app.config["SQLALCHEMY_DATABASE_URI"] = "mysql+pymysql://root:root@10.89.33.94:4001/lowcode_copy"
app.config['MINIO_URL'] = '10.89.33.94:4002'  # 服务端地址

app.config["SQLALCHEMY_DATABASE_URI"] = "mysql+pymysql://root:root@10.89.33.105:3098/lowcode_copy"
app.config['MINIO_URL'] = '10.89.33.105:5098'  # 服务端地址