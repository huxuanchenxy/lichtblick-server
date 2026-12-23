from datetime import datetime

from sqlalchemy import DateTime, Integer, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class JiqirenGuanli(Base):
    """机器人管理主表 t_jiqirenguanli。

    业务字段映射：
      name       -> c_jiqirenmingcheng   机器人名称
      model_id   -> c_jiqirenxinghao     机器人型号（字典 c_paixuhao，int）
      sample_freq-> c_sampling_freq      采样频率
      image_width-> c_image_width        图像宽
      image_height-> c_image_height      图像高
      image      -> c_jiqirentupian      机器人图片
    """

    __tablename__ = 't_jiqirenguanli'

    id: Mapped[int] = mapped_column(name="autoId", primary_key=True, autoincrement=True)
    jiqirenguanliId: Mapped[str] = mapped_column(String(40), name="jiqirenguanliId")
    createdOn: Mapped[datetime] = mapped_column(DateTime, name="createdOn")
    createdBy: Mapped[str] = mapped_column(String(40), name="createdBy")
    ownerUser: Mapped[str] = mapped_column(String(40), name="ownerUser")
    ownerDepartment: Mapped[str] = mapped_column(String(40), name="ownerDepartment")
    modifiedOn: Mapped[datetime] = mapped_column(DateTime, name="modifiedOn", nullable=True)
    modifiedBy: Mapped[str] = mapped_column(String(40), name="modifiedBy", nullable=True)
    is_deleted: Mapped[int] = mapped_column(SmallInteger, name="isDeleted", default=0)

    name: Mapped[str] = mapped_column(String(200), name="c_jiqirenmingcheng", nullable=True)
    model_id: Mapped[int] = mapped_column(Integer, name="c_jiqirenxinghao", nullable=True)
    sample_freq: Mapped[int] = mapped_column(Integer, name="c_sampling_freq", nullable=True)
    image_width: Mapped[int] = mapped_column(Integer, name="c_image_width", nullable=True)
    image_height: Mapped[int] = mapped_column(Integer, name="c_image_height", nullable=True)
    image: Mapped[str] = mapped_column(Text, name="c_jiqirentupian", nullable=True)


class JiqirenStream(Base):
    """机器人数据流从表 t_jiqirenstream（主表 jiqirenguanliId 的一对多子表）。

    业务字段映射：
      guanli_id    -> mdJiqirenguanliId   外键，存主表业务 ID jiqirenguanliId
      name         -> c_mingcheng         数据流名称
      feature      -> c_feature           特征
      decode_type  -> c_jiemaleixing      解码类型（字典 c_paixuhao，int）
      decode_value -> c_jiemaleixingzhi   解码类型值（如 position,velocity）
    """

    __tablename__ = 't_jiqirenstream'

    id: Mapped[int] = mapped_column(name="autoId", primary_key=True, autoincrement=True)
    jiqirenStreamId: Mapped[str] = mapped_column(String(40), name="jiqirenStreamId")
    createdOn: Mapped[datetime] = mapped_column(DateTime, name="createdOn")
    createdBy: Mapped[str] = mapped_column(String(40), name="createdBy")
    modifiedOn: Mapped[datetime] = mapped_column(DateTime, name="modifiedOn", nullable=True)
    modifiedBy: Mapped[str] = mapped_column(String(40), name="modifiedBy", nullable=True)
    is_deleted: Mapped[int] = mapped_column(SmallInteger, name="isDeleted", default=0)

    guanli_id: Mapped[str] = mapped_column(String(40), name="mdJiqirenguanliId", nullable=True)
    name: Mapped[str] = mapped_column(String(200), name="c_mingcheng", nullable=True)
    feature: Mapped[str] = mapped_column(String(200), name="c_feature", nullable=True)
    decode_type: Mapped[int] = mapped_column(Integer, name="c_jiemaleixing", nullable=True)
    decode_value: Mapped[str] = mapped_column(String(200), name="c_jiemaleixingzhi", nullable=True)
