from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, Integer, Numeric, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Caijixuqiu(Base):
    """采集需求表，对应明道云表 t_caijixuqiu（entityCode 1036）。

    字段映射（业务字段均按明道云物理列名）：
      caijixuqiuId  -> caijixuqiuId              业务 ID（0001036 + guid）
      name          -> c_caijixuqiumingcheng     采集需求名称
      task_type     -> c_renwuleixing            任务类型（字典 c_paixuhao，类型=任务类型）
      task_desc     -> c_renwumiaoshu            任务描述
      expected_date -> c_qiwangwanchengshijian   期望完成时间
      target_object -> c_caozuomubiao            操作目标
      target_location -> c_mubiaoweizhi          目标位置
      initial_state -> c_chushizhuangtai         初始状态
      success_criteria -> c_renwumubiao          任务目标（成功结束状态/成功标准）
      lighting      -> c_guangzhaofanwei         光照范围
      background    -> c_zhedangbili             遮挡比例（DECIMAL(18,6) 小数）
      data_duration -> c_shujushichang           数据时长
      avg_episode_duration -> c_pingjundantiaoshichang 平均单挑时长
      collect_process -> c_caijiguocheng         采集流程（操作流程/动作要求/多样性要求）
      collector_count -> c_caijiyuanshuju        采集员数量
    """
    __tablename__ = 't_caijixuqiu'

    id: Mapped[int] = mapped_column(name="autoId", primary_key=True, autoincrement=True)
    caijixuqiuId: Mapped[str] = mapped_column(String(40), name="caijixuqiuId")
    createdOn: Mapped[datetime] = mapped_column(DateTime, name="createdOn")
    createdBy: Mapped[str] = mapped_column(String(40), name="createdBy")
    ownerUser: Mapped[str] = mapped_column(String(40), name="ownerUser")
    ownerDepartment: Mapped[str] = mapped_column(String(40), name="ownerDepartment")
    modifiedOn: Mapped[datetime] = mapped_column(DateTime, name="modifiedOn", nullable=True)
    modifiedBy: Mapped[str] = mapped_column(String(40), name="modifiedBy", nullable=True)
    is_deleted: Mapped[int] = mapped_column(SmallInteger, name="isDeleted", default=0)

    name: Mapped[str] = mapped_column(String(200), name="c_caijixuqiumingcheng", nullable=True)
    task_type: Mapped[int] = mapped_column(Integer, name="c_renwuleixing", nullable=True)
    task_desc: Mapped[str] = mapped_column(String(200), name="c_renwumiaoshu", nullable=True)
    expected_date: Mapped[date] = mapped_column(Date, name="c_qiwangwanchengshijian", nullable=True)
    target_object: Mapped[str] = mapped_column(String(200), name="c_caozuomubiao", nullable=True)
    target_location: Mapped[str] = mapped_column(String(200), name="c_mubiaoweizhi", nullable=True)
    initial_state: Mapped[str] = mapped_column(String(200), name="c_chushizhuangtai", nullable=True)
    success_criteria: Mapped[str] = mapped_column(String(200), name="c_renwumubiao", nullable=True)
    lighting: Mapped[str] = mapped_column(String(200), name="c_guangzhaofanwei", nullable=True)
    background: Mapped[Decimal] = mapped_column(Numeric(18, 6), name="c_zhedangbili", nullable=True)
    data_duration: Mapped[int] = mapped_column(Integer, name="c_shujushichang", nullable=True)
    avg_episode_duration: Mapped[int] = mapped_column(Integer, name="c_pingjundantiaoshichang", nullable=True)
    collect_process: Mapped[str] = mapped_column(Text, name="c_caijiguocheng", nullable=True)
    collector_count: Mapped[int] = mapped_column(Integer, name="c_caijiyuanshuju", nullable=True)
