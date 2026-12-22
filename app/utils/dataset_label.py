# -*- coding: utf-8 -*-
"""给日志和错误信息提供「数据标识」。

统一规则（convert / merge / 调度器共用）：
    1. t_datalist 的上传名称 c_wenjianmingcheng（用户填的，最贴近业务语义）
    2. objectKey 里的真实文件名（上传名称没填时兜底）
    3. datalistId
    4. "未知数据"

objectKey 形态举例：
    .../zw0825.mcap                             -> zw0825.mcap
    .../zw0825-lerobot-20261221_134919.tar.gz   -> zw0825（convert 产物，丢了扩展名）
    .../a256ecd0...1df7.mcap                    -> uuid，不可读，视为没有名称

产物名是「源文件 stem + -lerobot/-hdf5/-merged-时间戳」，这里把后缀去掉；
去掉后若还是 32 位 uuid，说明上传时就没用真名，视为没有可读名称。
纯函数，不依赖 Flask / 数据库，方便单测。
"""
import re
from pathlib import PurePosixPath

# 32 位纯十六进制（可带扩展名，如 a256...1df7.mcap），视为 uuid 命名
_UUID_RE = re.compile(r"^(?:0001003-)?[0-9a-f]{32}(?:\.[0-9a-z]{1,5})?$", re.I)
# convert / merge 产物的后缀
_ARTIFACT_SUFFIX_RE = re.compile(r"-(?:lerobot|hdf5|merged)-\d{8}_\d{6}\.tar\.gz$", re.I)


def real_name(object_key: str) -> str:
    """从 objectKey 里取真实文件名；取不出可读名称时返回空串。"""
    if not object_key:
        return ""
    name = PurePosixPath(object_key).name
    name = _ARTIFACT_SUFFIX_RE.sub("", name)
    if _UUID_RE.match(name):
        return ""
    return name


def dataset_label(item: dict) -> str:
    """日志里的数据标识：上传名称 > objectKey 真名 > datalistId > 未知数据。"""
    item = item or {}
    filename = item.get("filename")
    if filename:
        return filename
    name = real_name(item.get("objectKey") or "")
    if name:
        return name
    datalist_id = item.get("datalistId") or item.get("mdDatalistId")
    if datalist_id:
        return str(datalist_id)
    return "未知数据"


def dataset_desc(item: dict) -> str:
    """完整描述「名称 (datalistId)」，只有一方时只显示一方。"""
    item = item or {}
    label = dataset_label(item)
    datalist_id = item.get("datalistId") or item.get("mdDatalistId")
    if datalist_id and str(datalist_id) != label:
        return f"{label} ({datalist_id})"
    return label
