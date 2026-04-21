from sqlalchemy import Integer, String, DateTime
from sqlalchemy.orm import Mapped, mapped_column
from app.db import Base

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
    