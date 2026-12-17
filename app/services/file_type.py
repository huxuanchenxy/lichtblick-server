# -*- coding: utf-8 -*-
"""源数据类型识别（决定要建哪些处理任务）。

只识别「上传进来的文件本身是什么」，与「要转成什么格式」（TaskType）是两件事：
  - FileType.MCAP   已经是 mcap                -> info -> quality
  - FileType.BAG    ROS1 bag，需先转 mcap     -> normalize -> info -> quality
  - FileType.OTHER  不处理，只入库
"""
from enum import Enum
from pathlib import Path

MCAP_MAGIC = b"\x89MCAP"
ROSBAG_MAGIC = b"#ROSBAG "


class FileType(str, Enum):
    MCAP = "mcap"
    BAG = "bag"
    OTHER = "other"


_EXT_MAP = {
    ".mcap": FileType.MCAP,
    ".bag": FileType.BAG,
}


def _ext(name: str) -> str:
    return Path(name or "").suffix.lower()


def detect(filename: str = "", object_key: str = "") -> FileType:
    """按文件名后缀识别；文件名没有后缀时退到对象 key 的后缀。"""
    ftype = _EXT_MAP.get(_ext(filename))
    if ftype is not None:
        return ftype
    ftype = _EXT_MAP.get(_ext(object_key))
    if ftype is not None:
        return ftype
    return FileType.OTHER


def detect_by_content(local_path) -> "FileType | None":
    """按魔数识别（Job 内部下载后可用，接口层不要调用，避免同步读文件）。"""
    try:
        with open(local_path, "rb") as f:
            magic = f.read(8)
    except OSError:
        return None
    if magic.startswith(MCAP_MAGIC):
        return FileType.MCAP
    if magic == ROSBAG_MAGIC:
        return FileType.BAG
    return None
