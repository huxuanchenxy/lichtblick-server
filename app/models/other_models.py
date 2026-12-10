from sqlalchemy import Integer, String, SmallInteger, DateTime, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base

class Options(Base):
    __tablename__ = 't_option_item'

    id: Mapped[int] = mapped_column(name="autoId", primary_key=True, autoincrement=True)
    key: Mapped[int] = mapped_column(name="value")
    fieldName: Mapped[str] = mapped_column(String(150), name="fieldName")
    entityName: Mapped[str] = mapped_column(String(150), name="entityName")
    label: Mapped[str] = mapped_column(String(190), name="label")



class Skill(Base):
    __tablename__ = 't_caijidongzuomuban'

    id: Mapped[int] = mapped_column(name="autoId", primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(name="caijidongzuomubanId", primary_key=True, autoincrement=True)
    label: Mapped[str] = mapped_column(String(200), name="c_caijidongzuomiaoshu")
    label_en: Mapped[str] = mapped_column(String(200), name="c_caijidongzuoyingwen")
    isDeleted: Mapped[int] = mapped_column(SmallInteger, name="isDeleted")

class Device(Base):
    __tablename__ = 't_shebeiliebiao'

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, name="autoId")
    shebeiliebiaoId: Mapped[str] = mapped_column(String(40), name="shebeiliebiaoId")
    isDeleted: Mapped[int] = mapped_column(SmallInteger, name="isDeleted")
    c_shebeimingcheng: Mapped[str] = mapped_column(String(200), name="c_shebeimingcheng")
    c_config: Mapped[str] = mapped_column(Text, name="c_config")
    c_sampling_freq: Mapped[int] = mapped_column(Integer, name="c_sampling_freq")
    c_min_episode_length: Mapped[int] = mapped_column(Integer, name="c_min_episode_length")
    c_state_topic: Mapped[str] = mapped_column(String(200), name="c_state_topic")
    c_action_topic: Mapped[str] = mapped_column(String(200), name="c_action_topic")
    c_state_msg_type: Mapped[str] = mapped_column(String(200), name="c_state_msg_type")
    c_action_msg_type: Mapped[str] = mapped_column(String(200), name="c_action_msg_type")
    c_image_width: Mapped[int] = mapped_column(Integer, name="c_image_width")
    c_image_height: Mapped[int] = mapped_column(Integer, name="c_image_height")

class DataProcessTask(Base):
    __tablename__ = 't_shujuchulirenwu'

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, name="autoId")
    shujuchulirenwuId: Mapped[str] = mapped_column(String(40), name="shujuchulirenwuId")
    createdOn: Mapped[str] = mapped_column(DateTime, name="createdOn")
    createdBy: Mapped[str] = mapped_column(String(40), name="createdBy")
    ownerUser: Mapped[str] = mapped_column(String(40), name="ownerUser")
    ownerDepartment: Mapped[str] = mapped_column(String(40), name="ownerDepartment")
    modifiedOn: Mapped[str] = mapped_column(DateTime, name="modifiedOn")
    modifiedBy: Mapped[str] = mapped_column(String(40), name="modifiedBy")
    isDeleted: Mapped[int] = mapped_column(SmallInteger, name="isDeleted")
    c_renwuleixing: Mapped[int] = mapped_column(SmallInteger, name="c_renwuleixing")
    c_renwuzhuangtai: Mapped[int] = mapped_column(SmallInteger, name="c_renwuzhuangtai")
    c_wenjianid: Mapped[int] = mapped_column(String(40), name="c_wenjianid")

class ConvertedFiles(Base):
    __tablename__ = 't_zhuanhuanliebiao'

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, name="autoId")
    zhuanhuanliebiaoId: Mapped[str] = mapped_column(String(40), name="zhuanhuanliebiaoId")
    createdOn: Mapped[str] = mapped_column(DateTime, name="createdOn")
    createdBy: Mapped[str] = mapped_column(String(40), name="createdBy")
    modifiedOn: Mapped[str] = mapped_column(DateTime, name="modifiedOn")
    modifiedBy: Mapped[str] = mapped_column(String(40), name="modifiedBy")
    isDeleted: Mapped[int] = mapped_column(SmallInteger, name="isDeleted")
    mdDatalistId: Mapped[str] = mapped_column(String(40), name="mdDatalistId")
    c_mubiaogeshi: Mapped[int] = mapped_column(SmallInteger, name="c_mubiaogeshi")
    c_wenjianweizhi: Mapped[str] = mapped_column(Text, name="c_wenjianweizhi")

