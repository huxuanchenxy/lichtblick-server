from sqlalchemy import Integer, String, SmallInteger
from sqlalchemy.orm import Mapped, mapped_column
from app.db import Base

class Options(Base):
    __tablename__ = 't_option_item'

    id: Mapped[int] = mapped_column(name="autoId", primary_key=True, autoincrement=True)
    fieldName: Mapped[str] = mapped_column(String(150), name="fieldName")
    entityName: Mapped[str] = mapped_column(String(150), name="entityName")
    label: Mapped[str] = mapped_column(String(190), name="label")



class Skill(Base):
    __tablename__ = 't_caijidongzuomuban'

    id: Mapped[int] = mapped_column(name="autoId", primary_key=True, autoincrement=True)
    description: Mapped[str] = mapped_column(String(200), name="c_caijidongzuoyingwen")
    description_zh: Mapped[str] = mapped_column(String(200), name="c_caijidongzuomiaoshu")
    isDeleted: Mapped[int] = mapped_column(SmallInteger, name="isDeleted")
