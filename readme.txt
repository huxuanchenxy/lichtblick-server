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

HDF5:
格式按照ALOHA规范存储

=============================================
低代码权限说明：
{
    "r21-1": 50,
}

键格式：r{entityCode}-{rightType}： value, 例如 "r21-1": 50， 表示实体21 的「查询」权限

entityCode： t_meta_entity表可以查到对应表的entityCode

rightType： 1=查询 2=新建 3=更新 4=删除 5=分配 6=分享

value：
0	无权限	false
10	本人	ownerUser = 当前用户ID
20	本部门	ownerDepartment = 当前部门ID
30	部门及以下	ownerDepartment in (本部门+所有子部门)
40	上级部门及以下	ownerDepartment in (上级部门+所有子部门)
50	全部	true（不拼任何过滤）


        if jobs:
            from flask import current_app
            from app.schedule.job_scheduler import tick_async
            tick_async(current_app._get_current_object())
