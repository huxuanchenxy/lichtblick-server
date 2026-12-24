# -*- coding: utf-8 -*-
"""机器人配置（/robot/get 的 data）-> convert 用的 topic 表。

配置形状（convert_job._load_robot_config 的返回）：

  {
    "id": "0001038-...", "name": "机器人名称", "modelId": "型号名",
    "sampleFreq": 30, "imageWidth": 640, "imageHeight": 480,
    "topics": [
      {"name": "io_teleop/joint_cmd", "toFeature": "action",
       "decodeType": "JointState", "decodeValue": "position"},
      {"name": "/ob_camera_01/color/image_raw/compressed",
       "toFeature": "observation.images.ob_camera_01",
       "decodeType": "CompressedImage", "decodeValue": None}
    ]
  }

这里只做纯字典转换（不碰数据库、不碰 Job）：

  build_topics(config) -> ({topic_key: {"name", "feature", "kind", "fields", "msg_type"}}, errors)
      kind     : TopicType.STATE / ACTION / IMAGE，只由 feature 前缀决定
      fields   : 要导出的字段（decodeValue 逗号分隔），空 = 整条消息
      msg_type : 解码类型（JointState / CompressedImage ...）
      errors   : [(topic 名, 原因)]，feature 判不出类型的条目，调用方负责报错

  feature 就是用户在前端填的导出目标名，也是产物（info.json / HDF5 数据集）里的名字：

    feature 前缀                       -> kind
    action / action.*                  -> ACTION
    observation.state / ...            -> STATE
    observation.images.<相机名>        -> IMAGE

  前缀对不上的一律报错，不按 topic 名猜。按 topic 名猜的 classify_by_name
  只留给「没配机器人」的老数据（convert_job 里使用）。

  同一个 feature 可以配多条 topic，拼成一根向量（如机械臂 + 夹爪都是 action）：
  字段相同或互补都行，维度按 topic 顺序拼接，names 接着编号；
  唯一不允许的是一个 feature 下有多条「整条消息」（不填 decodeValue）。
"""
import logging

from app.constants import TopicType

logger = logging.getLogger(__name__)

# 这些名字的字段才按 decodeValue 裁剪；其它字段（effort 等）照旧整条导出
CORE_FIELDS = ("position", "velocity")


def _clean(value):
    return str(value).strip() if value is not None else ""


def topic_key(name):
    """topic 名归一化：配置写 "action"，mcap 里是 "/action"，都收敛成 "action"。"""
    return _clean(name).lstrip("/")


def split_fields(value):
    """decodeValue "position,velocity" -> ["position", "velocity"]；兼容中文逗号与空格。"""
    text = _clean(value).replace("，", ",")
    return [f.strip() for f in text.split(",") if f.strip()]


def is_image_decode(decode_type):
    name = _clean(decode_type).lower()
    return name in ("compressedimage", "image")


def kind_from_feature(feature):
    """只按配置的 feature 前缀判定类型，判不出返回 UNKONWN（不做任何猜测）。

    feature 就是用户在前端填的导出目标名，也是产物里的名字：
      action / action.*            -> ACTION
      observation.state / ...      -> STATE
      observation.images.*         -> IMAGE
    """
    name = _clean(feature).lstrip("/").lower()
    if name == "action" or name.startswith("action."):
        return TopicType.ACTION
    if name == "observation.state" or name.startswith("observation.state."):
        return TopicType.STATE
    if name.startswith("observation.images."):
        return TopicType.IMAGE
    return TopicType.UNKONWN


FEATURE_HINT = ("action、observation.state、observation.images.<相机名>"
                "（或 observation.images.<相机名> 下的子项）")


def classify_by_name(name):
    """【遗留】只看 topic 名猜类型：仅用于没配机器人的老数据。

    配了机器人的一律用 kind_from_feature，不要在这里加新规则。
    """
    lower = _clean(name).lstrip("/").lower()
    if "joint_states" in lower:
        return TopicType.STATE
    if "joint_cmd" in lower:
        return TopicType.ACTION
    if any(h in lower for h in ("state", "static", "observation", "robot_state")):
        return TopicType.STATE
    if any(h in lower for h in ("action", "cmd", "command", "trajectory", "target")):
        return TopicType.ACTION
    return TopicType.UNKONWN


def _kind_of(item):
    """类型只认 feature；没填 feature 时才退到 decodeType（图像）和 topic 名。"""
    kind = kind_from_feature(item.get("toFeature"))
    if kind != TopicType.UNKONWN:
        return kind
    if not _clean(item.get("toFeature")) and is_image_decode(item.get("decodeType")):
        return TopicType.IMAGE
    return TopicType.UNKONWN


def build_topics(config):
    """config["topics"] -> {topic_key: topic 描述}。

    没配 name 的行忽略；同名 topic 以第一条为准。
    每条 topic 的 feature 必须是 action / observation.state / observation.images.*
    之一，判不出来就记进 errors 由调用方报错，不静默丢弃。
    返回 (topics, errors)，errors 是 [(topic 名, 原因)]。
    """
    topics = {}
    errors = []
    robot_name = _clean((config or {}).get("name")) or "该机器人"
    for item in (config or {}).get("topics") or []:
        name = _clean(item.get("name"))
        if not name:
            continue
        key = topic_key(name)
        if key in topics:
            logger.warning(f"机器人 {robot_name} 的 topic {name} 重复配置，只用第一条")
            continue
        feature = _clean(item.get("toFeature"))
        kind = _kind_of(item)
        if kind == TopicType.UNKONWN:
            reason = (f"feature 填的是「{feature or '空'}」，无法判定导出类型"
                      f"（要填 {FEATURE_HINT}）")
            if not feature:
                reason = f"没填 feature（要填 {FEATURE_HINT}）"
            logger.error(f"机器人 {robot_name} 的 topic {name} {reason}")
            errors.append((name, reason))
            continue
        topics[key] = {
            "name": name,
            "feature": feature,
            "kind": kind,
            "fields": split_fields(item.get("decodeValue")),
            "msg_type": _clean(item.get("decodeType")),
        }
    errors.extend(_check_feature_overlap(topics, robot_name))
    return topics, errors


def _check_feature_overlap(topics, robot_name):
    """同一个 feature 下的多个 topic：只有「字段完全无法区分」时才报错。

    允许合并的情况：
      - 字段互不重叠（一条 position、一条 velocity）-> 拼成一根向量
      - 字段相同（两条都 position，如机械臂 + 夹爪）-> 按 topic 顺序拼维度，
        names 接着编号（observation.state.position.0 … .15）

    报错的情况：
      - 图像：一个 feature 只能对应一个相机
      - 两条都配成「整条消息」（decodeValue 为空）：字段和维度都未知，
        无法确定拼出来是什么，也分不清哪段属于哪条 topic
    """
    by_feature = {}
    for topic in topics.values():
        by_feature.setdefault(topic["feature"], []).append(topic)

    problems = []
    for feature, group in by_feature.items():
        if len(group) < 2:
            continue
        names = "、".join(t["name"] for t in group)

        if group[0]["kind"] == TopicType.IMAGE:
            problems.append((group[-1]["name"],
                             f"feature「{feature}」被多个图像 topic 同时使用（{names}），"
                             f"一个 feature 只能对应一个相机"))
            continue

        whole = [t["name"] for t in group if not t["fields"]]
        if len(whole) >= 2:
            problems.append((group[-1]["name"],
                             f"feature「{feature}」下有多个 topic 没配导出字段"
                             f"（{'、'.join(whole)}）。同一个 feature 只能有一条"
                             f"「整条消息」的 topic，其余请用 decodeValue 指定字段"
                             f"（如 position），或者在设置里改成不同的 feature"))
    return problems


