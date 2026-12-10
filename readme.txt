环境安装：

python -m venv .venv
.\.venv\Scripts\Activate.ps1

pip install -r requirements.txt

初始化数据库
flask init-db

=====

docker compose build
docker compose up -d


wsl:
conda active lichtblick-server-py312
python -m lerobot.scripts.convert_dataset_v21_to_v30 --repo-id test --root ../../test/d1