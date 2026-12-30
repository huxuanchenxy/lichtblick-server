import json
from datetime import datetime

from sqlalchemy import DateTime, Integer, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

# 版本号缺省值：URL 未传 version 时使用
DEFAULT_VERSION = 'default'


class AnnonationVersion(Base):
    """标注版本表，对应表 t_annonation_version。

    同一个数据（fileid）可以有多份标注，用 version 区分：
      version 是用户自建的字符串标识（如 default、alice-run1），不是历史快照；
      同一版本原地覆盖保存，不保留修订历史。

    字段映射：
      id                -> autoId                自增主键
      annonationVersionId -> annonation_versionId 业务 ID（0001xxx + guid，唯一）
      fileid            -> c_dataId              数据 ID
      version           -> c_version             版本号（用户创建，字符串）
      content           -> c_content             标注内容 JSON：{"annotations": [...]}
      revision          -> c_revision            乐观锁版本号，每次成功保存 +1
      createdBy / createdOn                      创建人 / 创建时间
      modifiedBy / modifiedOn                    最后保存人 / 最后保存时间
      is_deleted        -> isDeleted             逻辑删除

    表上没有 (c_dataId, c_version) 唯一索引，重复由代码判断。
    """
    __tablename__ = 't_annonation_version'

    id: Mapped[int] = mapped_column(Integer, name="autoId", primary_key=True, autoincrement=True)
    annonationVersionId: Mapped[str] = mapped_column(String(40), name="annonation_versionId")
    fileid: Mapped[str] = mapped_column(String(40), name="c_dataId", nullable=True)
    version: Mapped[str] = mapped_column(String(200), name="c_version", default=DEFAULT_VERSION, nullable=True)
    content: Mapped[str] = mapped_column(Text, name="c_content", nullable=True)
    revision: Mapped[int] = mapped_column(Integer, name="c_revision", default=0, nullable=True)
    createdBy: Mapped[str] = mapped_column(String(40), name="createdBy")
    createdOn: Mapped[datetime] = mapped_column(DateTime, name="createdOn")
    modifiedBy: Mapped[str] = mapped_column(String(40), name="modifiedBy", nullable=True)
    modifiedOn: Mapped[datetime] = mapped_column(DateTime, name="modifiedOn", nullable=True)
    is_deleted: Mapped[int] = mapped_column(SmallInteger, name="isDeleted", default=0, nullable=True)
