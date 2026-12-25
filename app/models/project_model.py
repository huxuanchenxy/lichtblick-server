from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, Integer, Numeric, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Xiangmuliebiao(Base):
    """项目列表主表 t_xiangmuliebiao（entityCode 1006，业务 ID 前缀 0001006）。

    字段映射：
      id          -> autoId
      projectId   -> xiangmuliebiaoId   业务 ID（0001006 + guid）
      name        -> c_xiangmumingcheng 项目名称
      description -> c_xiangmumiaoshu   项目描述
    """
    __tablename__ = 't_xiangmuliebiao'

    id: Mapped[int] = mapped_column(name="autoId", primary_key=True, autoincrement=True)
    xiangmuliebiaoId: Mapped[str] = mapped_column(String(40), name="xiangmuliebiaoId")
    createdOn: Mapped[datetime] = mapped_column(DateTime, name="createdOn")
    createdBy: Mapped[str] = mapped_column(String(40), name="createdBy")
    ownerUser: Mapped[str] = mapped_column(String(40), name="ownerUser")
    ownerDepartment: Mapped[str] = mapped_column(String(40), name="ownerDepartment")
    modifiedOn: Mapped[datetime] = mapped_column(DateTime, name="modifiedOn", nullable=True)
    modifiedBy: Mapped[str] = mapped_column(String(40), name="modifiedBy", nullable=True)
    is_deleted: Mapped[int] = mapped_column(SmallInteger, name="isDeleted", default=0)

    name: Mapped[str] = mapped_column(String(200), name="c_xiangmumingcheng", nullable=True)
    description: Mapped[str] = mapped_column(String(200), name="c_xiangmumiaoshu", nullable=True)


class Xiangmuchengyuan(Base):
    """项目成员从表 t_xiangmuchengyuan（entityCode 1030，业务 ID 前缀 0001030）。

    字段映射：
      guanli_id  -> mdXiangmuliebiaoId  主从关联 Id（主表 xiangmuliebiaoId）
      member_id  -> c_chengyuan         成员（t_user.userId）
      member_name-> c_xiangmuchengyuan  项目成员（t_user.userName）
    """
    __tablename__ = 't_xiangmuchengyuan'

    id: Mapped[int] = mapped_column(name="autoId", primary_key=True, autoincrement=True)
    xiangmuchengyuanId: Mapped[str] = mapped_column(String(40), name="xiangmuchengyuanId")
    createdOn: Mapped[datetime] = mapped_column(DateTime, name="createdOn")
    createdBy: Mapped[str] = mapped_column(String(40), name="createdBy")
    modifiedOn: Mapped[datetime] = mapped_column(DateTime, name="modifiedOn", nullable=True)
    modifiedBy: Mapped[str] = mapped_column(String(40), name="modifiedBy", nullable=True)
    is_deleted: Mapped[int] = mapped_column(SmallInteger, name="isDeleted", default=0)

    parent_id: Mapped[str] = mapped_column(String(40), name="mdXiangmuliebiaoId", nullable=True)
    member_id: Mapped[str] = mapped_column(String(40), name="c_chengyuan", nullable=True)
    member_name: Mapped[str] = mapped_column(String(200), name="c_xiangmuchengyuan", nullable=True)


class Xiangmucaijixuqiu(Base):
    """项目采集需求从表 t_xiangmucaijixuqiu（entityCode 1042，业务 ID 前缀 0001042）。

    字段由采集需求表 t_caijixuqiu 复制而来，注意列名差异：
      t_caijixuqiu.c_caijiyuanshuju  -> t_xiangmucaijixuqiu.c_caijiyuanshuliang（采集员数量）
      其余业务列名与 t_caijixuqiu 一致。
    """
    __tablename__ = 't_xiangmucaijixuqiu'

    id: Mapped[int] = mapped_column(name="autoId", primary_key=True, autoincrement=True)
    xiangmucaijixuqiuId: Mapped[str] = mapped_column(String(40), name="xiangmucaijixuqiuId")
    createdOn: Mapped[datetime] = mapped_column(DateTime, name="createdOn")
    createdBy: Mapped[str] = mapped_column(String(40), name="createdBy")
    modifiedOn: Mapped[datetime] = mapped_column(DateTime, name="modifiedOn", nullable=True)
    modifiedBy: Mapped[str] = mapped_column(String(40), name="modifiedBy", nullable=True)
    is_deleted: Mapped[int] = mapped_column(SmallInteger, name="isDeleted", default=0)

    parent_id: Mapped[str] = mapped_column(String(40), name="mdXiangmuliebiaoId", nullable=True)
    task_type: Mapped[int] = mapped_column(Integer, name="c_renwuleixing", nullable=True)
    task_desc: Mapped[str] = mapped_column(String(200), name="c_renwumiaoshu", nullable=True)
    expected_date: Mapped[date] = mapped_column(Date, name="c_qiwangwanchengshijian", nullable=True)
    target_object: Mapped[str] = mapped_column(String(200), name="c_caozuomubiao", nullable=True)
    target_location: Mapped[str] = mapped_column(String(200), name="c_mubiaoweizhi", nullable=True)
    initial_state: Mapped[str] = mapped_column(String(200), name="c_chushizhuangtai", nullable=True)
    success_criteria: Mapped[str] = mapped_column(String(200), name="c_renwumubiao", nullable=True)
    data_duration: Mapped[int] = mapped_column(Integer, name="c_shujushichang", nullable=True)
    avg_episode_duration: Mapped[int] = mapped_column(Integer, name="c_pingjundantiaoshichang", nullable=True)
    collect_process: Mapped[str] = mapped_column(Text, name="c_caijiguocheng", nullable=True)
    collector_count: Mapped[int] = mapped_column(Integer, name="c_caijiyuanshuliang", nullable=True)
    lighting: Mapped[str] = mapped_column(String(200), name="c_guangzhaofanwei", nullable=True)
    background: Mapped[Decimal] = mapped_column(Numeric(18, 6), name="c_zhedangbili", nullable=True)


class Xiangmurenwudongzuo(Base):
    """项目任务动作从表 t_xiangmurenwudongzuo（entityCode 1043，业务 ID 前缀 0001043）。

    字段由任务动作表 t_renwudongzuonew 复制而来，逻辑一致：
      parent_id   -> mdXiangmuliebiaoId  主从关联 Id（主表 xiangmuliebiaoId）
      skill       -> c_skill           采集动作模版（字典「采集动作」c_paixuhao）
      objecta     -> c_objecta         操作物体（字典「操作物体」c_paixuhao，对应 {A}）
      objectb     -> c_objectb         操作目标（字典「操作目标」c_paixuhao，对应 {B}）
      descriptions-> c_descriptions    操作描述（模板占位符补全 + 用户补充）
    """
    __tablename__ = 't_xiangmurenwudongzuo'

    id: Mapped[int] = mapped_column(name="autoId", primary_key=True, autoincrement=True)
    xiangmurenwudongzuoId: Mapped[str] = mapped_column(String(40), name="xiangmurenwudongzuoId")
    createdOn: Mapped[datetime] = mapped_column(DateTime, name="createdOn")
    createdBy: Mapped[str] = mapped_column(String(40), name="createdBy")
    modifiedOn: Mapped[datetime] = mapped_column(DateTime, name="modifiedOn", nullable=True)
    modifiedBy: Mapped[str] = mapped_column(String(40), name="modifiedBy", nullable=True)
    is_deleted: Mapped[int] = mapped_column(SmallInteger, name="isDeleted", default=0)

    parent_id: Mapped[str] = mapped_column(String(40), name="mdXiangmuliebiaoId", nullable=True)
    skill: Mapped[int] = mapped_column(Integer, name="c_skill", nullable=True)
    objecta: Mapped[int] = mapped_column(Integer, name="c_objecta", nullable=True)
    objectb: Mapped[int] = mapped_column(Integer, name="c_objectb", nullable=True)
    descriptions: Mapped[str] = mapped_column(String(200), name="c_descriptions", nullable=True)
