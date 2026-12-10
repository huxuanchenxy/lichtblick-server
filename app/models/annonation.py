from sqlalchemy import SmallInteger, String, DateTime
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base

class Annonation(Base):
    __tablename__ = 'annonations'

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    fileid: Mapped[str] = mapped_column(String(50))
    starttime: Mapped[str] = mapped_column(String(50))
    endtime: Mapped[str] = mapped_column(String(50))
    skill: Mapped[str] = mapped_column(String(50))
    objecta: Mapped[str] = mapped_column(String(50))
    objectb: Mapped[str] = mapped_column(String(50))
    description: Mapped[str] = mapped_column(String(50))
    description_zh: Mapped[str] = mapped_column(String(50))
    attempts: Mapped[str] = mapped_column(String(50))
    username: Mapped[str] = mapped_column(String(50))

class AnnonationNew(Base):
    __tablename__ = 't_shujubiaozhu'

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, name="autoId")
    shujubiaozhuId: Mapped[str] = mapped_column(String(40), name="shujubiaozhuId")
    createdOn: Mapped[str] = mapped_column(DateTime, name="createdOn")
    createdBy: Mapped[str] = mapped_column(String(40), name="createdBy")
    modifiedOn: Mapped[str] = mapped_column(DateTime, name="modifiedOn")
    modifiedBy: Mapped[str] = mapped_column(String(40), name="modifiedBy")
    isDeleted: Mapped[int] = mapped_column(SmallInteger, name="isDeleted")
    fileid: Mapped[str] = mapped_column(String(40), name="mdDatalistId")
    c_biaozhumingcheng: Mapped[str] = mapped_column(String(200), name="c_biaozhumingcheng")
    starttime: Mapped[str] = mapped_column(String(50), name="c_kaishishijian2")
    endtime: Mapped[str] = mapped_column(String(50), name="c_jieshushijian2")
    skill: Mapped[str] = mapped_column(String(50), name="c_dongzuomuban")
    objecta: Mapped[int] = mapped_column(SmallInteger, name="c_caozuowuti")
    objectb: Mapped[int] = mapped_column(SmallInteger, name="c_caozuomubiao")
    description: Mapped[str] = mapped_column(String(50), name="c_miaoshuen")
    description_zh: Mapped[str] = mapped_column(String(50), name="c_miaoshuzh")
    quality: Mapped[str] = mapped_column(SmallInteger, name="c_jianchazhuangtai")
    stepId: Mapped[str] = mapped_column(SmallInteger, name="c_caijibuzhouid")
    # attempts: Mapped[str] = mapped_column(String(50))
    # username: Mapped[str] = mapped_column(String(50))
    