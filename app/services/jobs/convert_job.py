# -*- coding: utf-8 -*-
"""mcap → LeRobot / HDF5 转换 Job（自带完整调用链）。

  ConvertJob.run
    -> convert
         -> _load_marks       读标注（episode 时间段）
         -> _load_robot_config 读机器人 topic 配置
         -> to_mcap           .bag 先转 .mcap（同 normalize_job）
         -> McapDataProcess.process
              -> read_mcap_file       顺序解码 MCAP，按 topic 分类（state/action/image）
              -> TimeAligner          对齐到统一时间轴
              -> create_episodes      按标注切 episode
              -> process_episode      抽状态 / 动作 / 图像（JPEG）
         -> LerobotSaver / Hdf5Saver  落成数据集目录
         -> _upload_tarball           打 tar.gz 传回 MinIO；下载链接由 /other/jobs 现签

只做业务：不写 t_shujujob 状态、不写 t_rizhi、不写老的 t_zhuanhuanliebiao。
"""
import logging
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List

import cv2
import numpy as np
from mcap.reader import make_reader
from mcap_ros1.decoder import DecoderFactory as ROS1DecoderFactory
from mcap_ros2.decoder import DecoderFactory as ROS2DecoderFactory

from app.constants import JobType, TaskType, TopicType
from app.converter.Hdf5_saver import Hdf5Saver
from app.converter.Lerobot_saver import LerobotSaver
from app.converter.time_aligner import TimeAligner
from app.repos import AnnonationRepoNew, DictRepo, OtherRepo, RobotRepo
from app.services.jobs.base import FatalError, Job, SoftError
from app.services.jobs.normalize_job import _download, _upload_tarball, to_mcap
from app.services.jobs.robot_config import build_topics, classify_by_name, topic_key
from app.utils.dataset_label import dataset_desc

repoAnno = AnnonationRepoNew()
repoOther = OtherRepo()
repoRobot = RobotRepo()
dictRepo = DictRepo()
logger = logging.getLogger(__name__)


# ================================================================ 标注 / 设备配置
def _load_marks(fileid) -> List[dict]:
    """标注时间段 -> [{"description", "starttime", "endtime", "frames"}]。"""
    marks = []
    for item in repoAnno.get_by_fileid(fileid):
        starttime, endtime = item.starttime, item.endtime
        if starttime and endtime:
            marks.append({
                "description": item.description_zh,
                "starttime": float(starttime),
                "endtime": float(endtime),
                "frames": [],
            })
    return marks


def _load_task_desc(fileid) -> str:
    task = repoOther.get_task_of_episode(fileid)
    return task[-1] if task else ""


def _default_robot_config() -> dict:
    return {
        "robot_type": "custom_robot",
        "sampling_freq": 30,
        "image_width": 640,
        "image_height": 480,
    }


def _dict_name(dict_type, value):
    """字典 autoId -> 中文名；空值或查不到时原样返回。

    机器人表的 c_jiqirenxinghao / c_jiemaleixing 存的是字典 autoId
    （如 autoId=7 对应"大疆AAA"），不是 c_paixuhao。
    """
    if value is None or value == "":
        return value
    for item in dictRepo.get_all(dict_type):
        if str(item.id) == str(value):
            return item.label_zh
    return value


def _load_robot_config(deviceid) -> dict:
    """按机器人 ID（t_datalist.c_suoshushebei = t_jiqirenguanli.jiqirenguanliId）读配置。

    返回结构与 /robot/get 的 data 一致，只是把 streams 换成 topics：

      {
        "id": "0001038-...", "name": "机器人名称", "modelId": "型号名",
        "sampleFreq": 30, "imageWidth": 640, "imageHeight": 480,
        "topics": [
          {"name": "io_teleop/joint_cmd", "toFeature": "action",
           "decodeType": "JointState", "decodeValue": "position"},
          {"name": "/ob_camera_01/.../compressed", "toFeature": "observation.images.ob_camera_01",
           "decodeType": "CompressedImage"}            # 图像没有导出字段就不带 decodeValue
        ]
      }

    modelId / decodeType 已由字典 autoId 翻译成中文名。
    机器人不存在、没配数据流、或数据没挂设备时返回 None，调用方用默认配置。
    """
    if not deviceid:
        return None
    robot = repoRobot.get_next_by_robot_id(deviceid)
    if not robot:
        logger.warning("机器人配置未命中：%s（t_jiqirenguanli 没有这条记录），"
                       "按 topic 名自动识别", deviceid)
        return None
    return {
        "id": robot["id"],
        "name": robot["name"],
        "modelId": _dict_name("机器人型号", robot.get("modelId")),
        "sampleFreq": robot.get("sampleFreq"),
        "imageWidth": robot.get("imageWidth"),
        "imageHeight": robot.get("imageHeight"),
        "topics": [{
            "name": s.get("name"),
            "toFeature": s.get("feature"),
            "decodeType": _dict_name("解码类型", s.get("decodeType")),
            "decodeValue": s.get("decodeValue"),
        } for s in robot.get("streams") or []],
    }


def _topic_matches(item, topic_name) -> bool:
    """机器人配置里的 topic 名与 mcap 里的 topic 是否同一条（去前导 / 后比较）。"""
    configured = topic_key(item.get("name"))
    return configured != "" and configured == topic_key(topic_name)


# ================================================================ 消息解析
def get_message_type(msg):
    """从消息类名提取纯类型名（JointState / PoseStamped ...）。"""
    if msg is None:
        return None
    full_name = type(msg).__name__
    if "__" in full_name:
        return full_name.split("__")[-1]
    return full_name.split(".")[-1]


def extract_ros2_field(msg, field_path: str):
    current = msg
    for field in field_path.split("."):
        if not hasattr(current, field):
            return None
        current = getattr(current, field)
    return current


def extract_data_common(msg, fields) -> dict:
    data = {}
    for field in fields.keys():
        values = extract_ros2_field(msg, field)
        if values and len(values) > 0:
            data[field] = np.array(values, dtype=np.float32)
    return data


def extract_feature_common(msg, field, names, features):
    value = getattr(msg, field)
    if len(value) > 0:
        features[field] = {"dtype": "float32", "shape": [len(value)], "names": names}


def extract_feature_PoseStamped(features):
    features["position"] = {"dtype": "float32", "shape": [3], "names": ["x", "y", "z"]}
    features["orientation"] = {"dtype": "float32", "shape": [4], "names": ["qx", "qy", "qz", "qw"]}
    return features


def extract_data_PoseStamped(msg) -> dict:
    position = msg.pose.position
    orientation = msg.pose.orientation
    return {
        "position": np.array([position.x, position.y, position.z], dtype=np.float32),
        "orientation": np.array([orientation.x, orientation.y, orientation.z, orientation.w],
                                dtype=np.float32),
    }


def extract_feature_TwistStamped(features):
    features["linear"] = {"dtype": "float32", "shape": [3], "names": ["vx", "vy", "vz"]}
    features["angular"] = {"dtype": "float32", "shape": [3], "names": ["wx", "wy", "wz"]}
    return features


def extract_data_TwistStamped(msg) -> dict:
    linear = msg.twist.linear
    angular = msg.twist.angular
    return {
        "linear": np.array([linear.x, linear.y, linear.z], dtype=np.float32),
        "angular": np.array([angular.x, angular.y, angular.z], dtype=np.float32),
    }


def decode_image(msg):
    """Image / CompressedImage -> BGR numpy 数组；不支持的编码返回 None。"""
    if hasattr(msg, "format") and hasattr(msg, "data"):
        return cv2.imdecode(np.frombuffer(msg.data, dtype=np.uint8), cv2.IMREAD_COLOR)

    if hasattr(msg, "encoding") and hasattr(msg, "height"):
        img_array = np.frombuffer(msg.data, dtype=np.uint8)
        if msg.encoding == "rgb8":
            return cv2.cvtColor(img_array.reshape(msg.height, msg.width, 3), cv2.COLOR_RGB2BGR)
        if msg.encoding == "bgr8":
            return img_array.reshape(msg.height, msg.width, 3)
        if msg.encoding == "mono8":
            return img_array.reshape(msg.height, msg.width)
        if msg.encoding == "16UC1":
            img_16u = np.frombuffer(msg.data, dtype=np.uint16).reshape(msg.height, msg.width)
            return cv2.cvtColor((img_16u >> 8).astype(np.uint8), cv2.COLOR_GRAY2BGR)
        return None

    raise TypeError(f"不支持的消息类型: {type(msg)}")


# ================================================================ 转换主体
class McapDataProcess:
    def __init__(self, mcap_path, robot_config: Dict[str, Any], marks, log, label: str = "",
                 topics: Dict[str, dict] = None):
        self.mcap_path = mcap_path
        self.config = robot_config
        self.marks = marks
        self.log = log
        # 日志前缀：并发跑多个 convert 时，t_rizhi 里靠它区分是哪条数据
        self.label = label
        # 机器人配置里的 topic 表 {topic_key: {name, feature, kind, fields, msg_type}}
        self.topics: Dict[str, dict] = topics or {}
        self.topic_feature: Dict[str, dict] = {}
        # 被跳过的 topic 及原因，结束时打印汇总；失败时用于讲清楚为什么没有数据
        self.skipped_topics: Dict[str, str] = {}
        # 图像解码失败计数：topic -> 次数（避免逐帧刷日志）
        self.image_failures: Dict[str, int] = {}

    def get_topic_type_feature(self, topic_name, msg):
        """按机器人配置判定 topic 类型（state / action / image），并生成 feature 描述。

        只看配置（convert 时会把 McapDataProcess.topics 作为 self.topics 传进来）：
          - 配置里有的 topic：用配置的类型
          - 配置里没有、或压根没配机器人：按 topic 名猜（joint_states / joint_cmd 等）
        state / action 按 decodeValue 裁剪字段（见下方 keep）。
        """
        short = topic_key(topic_name)
        msg_type = get_message_type(msg)
        configured = (self.topics or {}).get(short)

        if configured:
            topic_type = TopicType(configured["kind"])
        else:
            # 配置里没有：按 topic 名猜；消息本身是图像的一律按图像走
            if msg_type in ("CompressedImage", "Image"):
                topic_type = TopicType.IMAGE
            else:
                topic_type = classify_by_name(topic_name)
            if topic_type != TopicType.UNKONWN:
                self.log.info(f"[{self.label}] 主题 {topic_name} 不在机器人配置里，"
                              f"按 topic 名识别为 {TopicType(topic_type).name}")

        features = {}
        feature_name = (configured or {}).get("feature")
        if topic_type == TopicType.UNKONWN:
            self.skipped_topics[topic_name] = "不是 state/action/image 话题"
            self.log.info(f"[{self.label}] 不导出主题 {topic_name}"
                          f"（不是 state/action/image 话题，消息类型 {msg_type}）")
            return topic_type, features

        try:
            if msg_type == "JointState":
                extract_feature_common(msg, "position", msg.name, features)
                extract_feature_common(msg, "velocity", msg.name, features)
            elif msg_type == "JointTrajectory":
                extract_feature_common(msg.points[0], "positions", msg.joint_names, features)
                extract_feature_common(msg.points[0], "velocities", msg.joint_names, features)
            elif msg_type == "PoseStamped":
                extract_feature_PoseStamped(features)
            elif msg_type == "TwistStamped":
                extract_feature_TwistStamped(features)
            elif msg_type in ("CompressedImage", "Image"):
                img = decode_image(msg)
                if img is not None:
                    _, _, c = img.shape
                    w = self.config.get("image_width", 640)
                    h = self.config.get("image_height", 480)
                    features["image"] = {
                        "dtype": "video",
                        "shape": [h, w, c],
                        "names": ["height", "width", "channels"],
                        "info": None,
                    }
            else:
                self.skipped_topics[topic_name] = f"不支持的消息类型 {msg_type}"
                self.log.info(f"[{self.label}] 不支持消息类型：{msg_type}。不导出主题 {topic_name}")
        except Exception as e:
            # 单条话题解析失败不应让整个转换挂掉：记下来跳过，最后在汇总里说明
            self.skipped_topics[topic_name] = f"解析首帧失败 {type(e).__name__}: {e}"
            self.log.info(f"[{self.label}] 话题 {topic_name} 首帧解析失败（{type(e).__name__}: {e}），不导出")
            return TopicType.UNKONWN, {}

        # 按配置的 decodeValue 裁剪：state/action 只留指定字段
        keep = (configured or {}).get("fields") or []
        if keep and topic_type != TopicType.IMAGE:
            dropped = [f for f in features if f not in keep]
            features = {f: v for f, v in features.items() if f in keep}
            if dropped:
                self.log.info(f"[{self.label}] 主题 {topic_name} 按配置只导出 {keep}，"
                              f"忽略 {dropped}")
            if not features:
                self.skipped_topics[topic_name] = f"配置的导出字段 {keep} 在消息里没有"
                self.log.info(f"[{self.label}] 话题 {topic_name} 配置导出字段 {keep} 取不到，不导出")
                return TopicType.UNKONWN, {}

        if topic_type != TopicType.IMAGE and feature_name:
            self.log.info(f"[{self.label}] 主题 {topic_name} 按机器人配置导出为 {feature_name}")
        return topic_type, features

    def read_mcap_file(self) -> Dict[str, List]:
        """按机器人配置读出需要导出的 topic -> [{timestamp(秒), data}]，其余话题跳过。

        只解码配置里有的 topic：没配的（/tf、/robot_description 等）连 ROS 消息
        都不解析，大 mcap 能省不少时间和内存。
        没配机器人（config 为空）时才退回老行为：按 topic 名猜。
        """
        with open(self.mcap_path, "rb") as f:
            data = f.read()
        reader = make_reader(BytesIO(data),
                             decoder_factories=[ROS2DecoderFactory(), ROS1DecoderFactory()])

        configured = self.topics or {}
        skip_all = self.config.get("skip_unconfigured", False) and bool(configured)
        topic_data, topic_feature, topic_skip = {}, {}, {}
        for _schema, channel, message, ros_msg in reader.iter_decoded_messages():
            topic_name = channel.topic
            if topic_name in topic_skip:
                continue
            if topic_name not in topic_data:
                if skip_all and topic_key(topic_name) not in configured:
                    topic_skip[topic_name] = True
                    self.skipped_topics.setdefault(topic_name, "不在机器人配置里")
                    continue
                topic_type, feature = self.get_topic_type_feature(topic_name, ros_msg)
                if topic_type != TopicType.UNKONWN and feature:
                    topic_data[topic_name] = []
                    entry = {
                        "type": topic_type,
                        "feature": feature,
                        # 映射的 feature 名，saver 用它决定列名 / 视频目录名
                        "feature_name": (configured.get(topic_key(topic_name)) or {})
                                         .get("feature"),
                    }
                    topic_feature[topic_name] = entry
                else:
                    # get_topic_type_feature 已记录原因；这里补一条「类型对但取不出 feature」
                    if topic_type != TopicType.UNKONWN:
                        msg_type = get_message_type(ros_msg)
                        reason = f"话题类型 {msg_type} 无法生成 feature（首帧为空或图像解码失败）"
                        self.skipped_topics.setdefault(topic_name, reason)
                        self.log.info(f"[{self.label}] {reason}，不导出主题 {topic_name}")
                    topic_skip[topic_name] = True
                    continue
            topic_data[topic_name].append({
                "timestamp": message.log_time / 1e9,
                "data": ros_msg,
            })
        self.topic_feature = topic_feature
        if skip_all:
            # 配置了却没出现在 mcap 里的话题单独提示：多半是 topic 名填错了
            missing = [v["name"] for k, v in configured.items()
                       if k not in {topic_key(t) for t in topic_feature}]
            if missing:
                self.log.info(f"[{self.label}] 机器人配置里的这些 topic 在 mcap 中没找到"
                              f"（或取不出数据）：{missing}")
        return topic_data

    def create_episodes(self, aligned_frames: List[Dict]) -> List[dict]:
        """按标注切 episode；没有标注就整段算一个。"""
        episodes = self.marks or []
        if not episodes:
            episodes.append({
                "description": "",
                "starttime": aligned_frames[0]["timestamp"],
                "endtime": aligned_frames[-1]["timestamp"],
                "frames": [],
            })
        for frame in aligned_frames:
            for item in episodes:
                if item["starttime"] <= frame["timestamp"] <= item["endtime"]:
                    item["frames"].append(frame)
        return episodes

    def extract_compressed_image(self, msg, width, height, topic_name=""):
        img_bgr = decode_image(msg)
        if img_bgr is None:
            fmt = getattr(msg, "encoding", None) or getattr(msg, "format", "")
            # 按 topic 计数，避免成千上万帧失败时刷屏，最后在保存失败时给出总数
            self.image_failures[topic_name] = self.image_failures.get(topic_name, 0) + 1
            if self.image_failures[topic_name] <= 3:
                self.log.info(f"[{self.label}] 图像解码失败，topic {topic_name}，format: {fmt}")
            return None
        h, w = img_bgr.shape[:2]
        if width > 0 and height > 0 and (w, h) != (width, height):
            img_bgr = cv2.resize(img_bgr, (width, height))
        _, jpeg_data = cv2.imencode(".jpg", img_bgr, [cv2.IMWRITE_JPEG_QUALITY, 90])
        return jpeg_data

    def process_episode(self, episode_frames: List[Dict], episode_idx: int) -> dict:
        timestamps, images_dict, data_dict = [], {}, {}
        for frame in episode_frames:
            timestamps.append(frame["timestamp"])
            for topic, msg in frame.items():
                topic_feature = self.topic_feature.get(topic)
                if not topic_feature:
                    continue
                if topic_feature["type"] == TopicType.IMAGE:
                    images_dict.setdefault(topic, []).append(
                        self.extract_compressed_image(
                            msg,
                            self.config.get("image_width", 640),
                            self.config.get("image_height", 480),
                            topic_name=topic,
                        )
                    )
                    continue

                fields = topic_feature["feature"]
                msg_type = get_message_type(msg)
                data = None
                if msg_type == "JointState":
                    data = extract_data_common(msg, fields)
                elif msg_type == "JointTrajectory":
                    data = extract_data_common(msg.points[0], fields)
                elif msg_type == "PoseStamped":
                    data = extract_data_PoseStamped(msg)
                elif msg_type == "TwistStamped":
                    data = extract_data_TwistStamped(msg)
                data_dict.setdefault(topic, []).append(data)

        return {
            "index": episode_idx,
            "timestamps": timestamps,
            "data": data_dict,
            "images": images_dict,
        }

    def process(self) -> List[dict]:
        topic_data = self.read_mcap_file()
        if not topic_data:
            raise FatalError(f"没有可导出的话题，无法转换。{self._skipped_summary()}")
        sampling_freq = self.config.get("sampling_freq", 30)
        aligner = TimeAligner(sampling_freq=sampling_freq, tolerance_ratio=1.5)
        aligned_frames = aligner.align_topics(topic_data)[:-1]  # 末帧间隔不一定满 1/30 秒
        if not aligned_frames:
            raise FatalError(
                f"话题无法对齐到统一时间轴（采样 {sampling_freq}Hz），没有可用帧。"
                f"已识别话题：{sorted(topic_data)}"
            )

        episodes = self.create_episodes(aligned_frames)
        total = len(episodes)
        self.log.info(f"[{self.label}] 共 {total} 个 episodes，已识别话题 {sorted(topic_data)}")
        if self.skipped_topics:
            self.log.info(f"[{self.label}] {self._skipped_summary()}")

        episodes_processed = []
        empty_episodes = []
        for idx, episode in enumerate(episodes):
            if not episode["frames"]:
                empty_episodes.append(idx + 1)
                self.log.info(f"[{self.label}] 跳过 Episode {idx + 1}/{total}：此时间段没有对齐后的帧"
                              f"（{episode['starttime']:.3f} ~ {episode['endtime']:.3f}）")
                continue
            self.log.info(f"[{self.label}] 处理 Episode {idx + 1}/{total}，{len(episode['frames'])} 帧")
            processed = self.process_episode(episode["frames"], idx)
            processed["description"] = episode["description"]
            episodes_processed.append(processed)
        if not episodes_processed:
            raise FatalError(
                f"{total} 个标注时间段内都没有可导出的帧，无法生成数据集。"
                f"{self._skipped_summary()}；"
                f"空 Episode：{empty_episodes}"
            )

        # 图像解码失败要单独报：全失败时 saver 会写出空视频或直接崩在底层
        if self.image_failures:
            for episode in episodes_processed:
                for topic, images in episode["images"].items():
                    if topic in self.image_failures and all(img is None for img in images):
                        raise FatalError(
                            f"话题 {topic} 的图像全部解码失败（{self.image_failures[topic]} 帧），"
                            f"无法生成视频。数据 {self.label}，请检查编码格式（支持 jpeg/png 压缩图、"
                            f"rgb8/bgr8/mono8/16UC1 原始图）"
                        )
            detail = "；".join(f"{t} 失败 {n} 帧" for t, n in self.image_failures.items())
            self.log.info(f"[{self.label}] 警告：部分图像帧解码失败（{detail}），这些帧以空图写入")
        return episodes_processed

    def _skipped_summary(self) -> str:
        """把被跳过的 topic 和原因拼成一句话，用于失败信息。"""
        if not self.skipped_topics:
            return "（没有识别到任何话题）"
        detail = "；".join(f"{topic}（{reason}）" for topic, reason in self.skipped_topics.items())
        return f"已跳过的话题：{detail}"


def _job_label(fileid, filename, object_key="") -> str:
    """日志前缀：objectKey 真名 > 上传名称 > datalistId，带 id 便于检索。"""
    return dataset_desc({"objectKey": object_key, "filename": filename,
                         "datalistId": fileid})


# ================================================================ 转换纯函数
def convert(bucket_name, object_name, deviceid, fileid, tasktype, log,
            filename=None) -> dict:
    """mcap -> LeRobot/HDF5，产物 tar.gz 上传，返回 {"objectKey"}。

    导出的 topic 完全由机器人配置决定（配置里的 topics）；机器人没配或数据没挂机器人时，
    退回按 topic 名识别，与改造前一致。
    """
    label = _job_label(fileid, filename, object_name)
    log.info(f"[{label}] 开始转换：{bucket_name}/{object_name}。机器人设备：{deviceid}")
    local = _download(bucket_name, object_name)
    marks = _load_marks(fileid)

    robot = _load_robot_config(deviceid)
    topics, errors = build_topics(robot) if robot else ({}, [])
    config = _default_robot_config()
    config["task_info"] = {"task": _load_task_desc(fileid), "marks": marks}
    if robot:
        config["robot_type"] = robot.get("name") or config["robot_type"]
        config["sampling_freq"] = robot.get("sampleFreq") or config["sampling_freq"]
        config["image_width"] = robot.get("imageWidth") or config["image_width"]
        config["image_height"] = robot.get("imageHeight") or config["image_height"]
        # 配置了机器人就只导配置里的 topic；没配成的 topic 也不导，避免凭空多出列
        config["skip_unconfigured"] = True
        state_names = [t["name"] for t in topics.values() if t["kind"] == TopicType.STATE]
        action_names = [t["name"] for t in topics.values() if t["kind"] == TopicType.ACTION]
        image_names = [t["name"] for t in topics.values() if t["kind"] == TopicType.IMAGE]
        log.info(f"[{label}] 使用机器人配置：{robot.get('name')}（{deviceid}）；"
                 f"state={state_names} action={action_names} image={image_names} "
                 f"采样 {config['sampling_freq']}Hz")
        if errors:
            detail = "；".join(f"{name}：{reason}" for name, reason in errors)
            raise FatalError(
                f"机器人 {robot.get('name')}（{deviceid}）有 {len(errors)} 条 topic 配置"
                f"的 feature 无法识别，请在前端改正后重新导出。{detail}（数据 {label}）"
            )
        if not topics:
            raise FatalError(f"机器人 {robot.get('name')}（{deviceid}）没有可用的 topic 配置，"
                             f"无法确定要导出哪些数据（数据 {label}）")
    else:
        log.info(f"[{label}] 没有可用的机器人配置，按 topic 名识别 state / action / image")

    mcap_path = Path(to_mcap(local))
    mdp = McapDataProcess(str(mcap_path), config, marks, log, label=label, topics=topics)
    data_processed = mdp.process()
    config["feature"] = mdp.topic_feature
    output_dir = mcap_path.parent / mcap_path.stem

    if tasktype == TaskType.LEROBOT:
        LerobotSaver(data_processed, output_dir, config).save()
        subname = "lerobot"
    elif tasktype == TaskType.HDF5:
        Hdf5Saver(data_processed, output_dir, config).save()
        subname = "hdf5"
    else:
        raise FatalError(f"不支持的任务类型: {tasktype}（数据 {label}）")

    log.info(f"[{label}] 开始打包上传：{output_dir}")
    result = _upload_tarball(bucket_name, object_name, output_dir, subname)
    log.info(f"[{label}] 已上传数据集：{bucket_name}/{result['objectKey']}")
    return result


# ================================================================ Job
class ConvertJob(Job):
    """mcap -> LeRobot/HDF5，产物 tar.gz 上传，返回 {"objectKey", "position"}。"""
    job_type = JobType.CONVERT
    max_running = 3
    lease_seconds = 3600 * 6

    def run(self, job, log):
        params = job.get("jobParams") or {}
        bucket = params.get("bucket")
        # normalize 成功后会把 mcapObjectKey 回填进来
        object_key = params.get("mcapObjectKey") or params.get("objectKey")
        fileid = job.get("mdDatalistId")
        filename = params.get("filename")
        label = _job_label(fileid, filename)
        if not bucket or not object_key:
            raise FatalError(f"任务参数缺少 bucket / objectKey（数据 {label}）")

        task_type = int(params.get("taskType") or int(TaskType.LEROBOT))
        try:
            result = convert(
                bucket_name=bucket,
                object_name=object_key,
                deviceid=params.get("deviceId"),
                fileid=fileid,
                tasktype=task_type,
                log=log,
                filename=filename,
            )
        except FileNotFoundError as e:
            raise SoftError(f"源文件不存在（数据 {label}）：{bucket}/{object_key}") from e
        except (SoftError, FatalError):
            raise
        except ValueError as e:
            raise FatalError(f"转换失败（数据 {label}）：{e}") from e
        except Exception as e:
            # 未预期异常保持原来的「可重试」语义（磁盘/网络抖动等），
            # 但补上数据标识和异常类型，避免只看到一个裸异常字符串。
            raise SoftError(f"转换异常（数据 {label}，{bucket}/{object_key}）："
                            f"{type(e).__name__}: {e}") from e

        log.info(f"[{label}] 转换完成：{bucket}/{result['objectKey']}")
        return result
