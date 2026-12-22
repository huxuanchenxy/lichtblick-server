from datetime import datetime

from sqlalchemy import DateTime, Integer, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Renwudongzuo(Base):
    """任务动作表，对应明道云表 t_renwudongzuonew（entityCode 1041）。

    字段映射：
      id           -> autoId            自增主键
      renwudongzuonewId -> 业务 ID（0001041 + guid）
      skill        -> c_skill           采集动作（字典 t_shujuzidian 项 id，类型=采集动作）
      objecta      -> c_objecta         操作物体（字典项 id，类型=操作物体，对应占位符 {A}）
      objectb      -> c_objectb         操作目标（字典项 id，类型=操作目标，对应占位符 {B}）
      descriptions -> c_descriptions    操作描述（占位符补全后的完整文本，可含补充信息）
    """
    __tablename__ = 't_renwudongzuonew'

    id: Mapped[int] = mapped_column(name="autoId", primary_key=True, autoincrement=True)
    renwudongzuonewId: Mapped[str] = mapped_column(String(40), name="renwudongzuonewId")
    createdOn: Mapped[datetime] = mapped_column(DateTime, name="createdOn")
    createdBy: Mapped[str] = mapped_column(String(40), name="createdBy")
    ownerUser: Mapped[str] = mapped_column(String(40), name="ownerUser")
    ownerDepartment: Mapped[str] = mapped_column(String(40), name="ownerDepartment")
    modifiedOn: Mapped[datetime] = mapped_column(DateTime, name="modifiedOn", nullable=True)
    modifiedBy: Mapped[str] = mapped_column(String(40), name="modifiedBy", nullable=True)
    is_deleted: Mapped[int] = mapped_column(SmallInteger, name="isDeleted", default=0)

    skill: Mapped[int] = mapped_column(Integer, name="c_skill", nullable=True)
    objecta: Mapped[int] = mapped_column(Integer, name="c_objecta", nullable=True)
    objectb: Mapped[int] = mapped_column(Integer, name="c_objectb", nullable=True)
    descriptions: Mapped[str] = mapped_column(String(200), name="c_descriptions", nullable=True)
