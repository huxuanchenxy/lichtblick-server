from datetime import datetime

from sqlalchemy import DateTime, Integer, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class DictItem(Base):
    """数据字典项，对应明道云表 t_shujuzidian。

    字段映射（沿用旧 t_dict 的 Python 属性名，业务逻辑不变）：
      id         -> autoId          自增主键
      dict_type  -> c_leixing       类型
      label_zh   -> c_zhongwenmingcheng  中文名称
      label_en   -> c_yingwenmingcheng   英文名称
      sort_order -> c_paixuhao      code（按类型自增：首个 1，后续 +1，不可编辑）
      is_visible -> c_shifouxianshi 是否显示（1 显示 / 0 不显示，仅开发人员在库中调整）
      is_deleted -> isDeleted       逻辑删除
    """

    __tablename__ = 't_shujuzidian'

    id: Mapped[int] = mapped_column(name="autoId", primary_key=True, autoincrement=True)
    shujuzidianId: Mapped[str] = mapped_column(String(40), name="shujuzidianId")
    createdOn: Mapped[datetime] = mapped_column(DateTime, name="createdOn")
    createdBy: Mapped[str] = mapped_column(String(40), name="createdBy")
    ownerUser: Mapped[str] = mapped_column(String(40), name="ownerUser")
    ownerDepartment: Mapped[str] = mapped_column(String(40), name="ownerDepartment")
    modifiedOn: Mapped[datetime] = mapped_column(DateTime, name="modifiedOn")
    modifiedBy: Mapped[str] = mapped_column(String(40), name="modifiedBy")

    dict_type: Mapped[str] = mapped_column(String(200), name="c_leixing")
    label_zh: Mapped[str] = mapped_column(String(200), name="c_zhongwenmingcheng")
    label_en: Mapped[str] = mapped_column(String(200), name="c_yingwenmingcheng")
    sort_order: Mapped[int] = mapped_column(Integer, name="c_paixuhao", default=0)
    is_visible: Mapped[int] = mapped_column(SmallInteger, name="c_shifouxianshi", default=1)
    is_deleted: Mapped[int] = mapped_column(SmallInteger, name="isDeleted", default=0)
