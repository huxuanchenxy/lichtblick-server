pip install -U Flask-SQLAlchemy
pymysql flask-cors


初始化数据库
flask init-db


===========================
pip install mcap mcap-ros2-support pandas numpy opencv-python 
pip install pyarrow minio


pip freeze > requirements1.txt

docker compose build
docker compose up -d


======================================
编写 Dockerfile：
创建一个名为 Dockerfile 的文件，指定基础镜像、安装 Conda 或直接用带 Conda 的基础镜像，然后创建环境并安装依赖。

dockerfile
# 基于 Conda 基础镜像
FROM anaconda/miniconda:latest

# 创建工作目录
WORKDIR /app

# 设置 Conda 环境变量，避免交互问题
ENV CONDA_PLUGINS_AUTO_ACCEPT_TOS=true

# 创建名为 'lerobot-env' 的 Conda 环境，并安装 Python
RUN conda create -n lerobot-env python=3.10 -y

# （可选）激活环境并安装 LeRobot 的依赖
# 注意：这里的安装命令通常需要先激活环境
SHELL ["conda", "run", "-n", "lerobot-env", "/bin/bash", "-c"]
RUN pip install lerobot

# 设置容器启动时自动激活环境
# 或者直接使用 conda run 来执行后续命令

=====
docker build -t lerobot-with-conda .

# 运行镜像，并在启动时激活环境执行命令
docker run -it lerobot-with-conda conda run -n lerobot-env python