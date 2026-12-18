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
         -> _upload_tarball           打 tar.gz 传回 MinIO，并生成 7 天预签名链接

只做业务：不写 t_shujujob 状态、不写 t_rizhi、不写老的 t_zhuanhuanliebiao。
"""
import re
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
from app.repos import AnnonationRepoNew, OtherRepo
from app.services.jobs.base import FatalError, Job, SoftError
from app.services.jobs.normalize_job import _download, _upload_tarball, to_mcap

repoAnno = AnnonationRepoNew()
repoOther = OtherRepo()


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


def _load_robot_config(deviceid) -> dict:
    config = repoOther.get_device_config(deviceid) if deviceid else None
    if config is None:
        return _default_robot_config()
    return config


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
    def __init__(self, mcap_path, robot_config: Dict[str, Any], marks, log):
        self.mcap_path = mcap_path
        self.config = robot_config
        self.marks = marks
        self.log = log
        self.topic_feature: Dict[str, dict] = {}

    def get_topic_type_feature(self, topic_name, msg):
        """判断 topic 类型（state / action / image），并生成该话题的 feature 描述。"""
        topic_type = TopicType.UNKONWN
        state_topic = self.config.get("state_topic", [])
        if not state_topic:
            if re.search("joint_states", topic_name, re.IGNORECASE):
                topic_type = TopicType.STATE
        elif any(item["name"] == topic_name for item in state_topic):
            topic_type = TopicType.STATE

        action_topic = self.config.get("action_topic", [])
        if not action_topic:
            if re.search("joint_cmd", topic_name, re.IGNORECASE):
                topic_type = TopicType.ACTION
        elif any(item["name"] == topic_name for item in action_topic):
            topic_type = TopicType.ACTION

        msg_type = get_message_type(msg)
        if msg_type in ("CompressedImage", "Image"):
            topic_type = TopicType.IMAGE

        features = {}
        if topic_type == TopicType.UNKONWN:
            self.log.info(f"不导出主题{topic_name}")
            return topic_type, features

        if msg_type == "JointState":
            extract_feature_common(msg, "position", msg.name, features)
        elif msg_type == "JointTrajectory":
            extract_feature_common(msg.points[0], "positions", msg.joint_names, features)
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
            self.log.info(f"不支持消息类型：{msg_type}。不导出主题{topic_name}")
        return topic_type, features

    def read_mcap_file(self) -> Dict[str, List]:
        """读出所有可导出话题 -> [{timestamp(秒), data}]，其余话题跳过。"""
        with open(self.mcap_path, "rb") as f:
            data = f.read()
        reader = make_reader(BytesIO(data),
                             decoder_factories=[ROS2DecoderFactory(), ROS1DecoderFactory()])

        topic_data, topic_feature, topic_skip = {}, {}, {}
        for _schema, channel, message, ros_msg in reader.iter_decoded_messages():
            topic_name = channel.topic
            if topic_name in topic_skip:
                continue
            if topic_name not in topic_data:
                topic_type, feature = self.get_topic_type_feature(topic_name, ros_msg)
                if topic_type != TopicType.UNKONWN and feature:
                    topic_data[topic_name] = []
                    topic_feature[topic_name] = {"type": topic_type, "feature": feature}
                else:
                    topic_skip[topic_name] = True
                    continue
            topic_data[topic_name].append({
                "timestamp": message.log_time / 1e9,
                "data": ros_msg,
            })
        self.topic_feature = topic_feature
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

    def extract_compressed_image(self, msg, width, height):
        img_bgr = decode_image(msg)
        if img_bgr is None:
            fmt = getattr(msg, "encoding", None) or getattr(msg, "format", "")
            self.log.info(f"图像解码失败，format: {fmt}")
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
        sampling_freq = self.config.get("sampling_freq", 30)
        aligner = TimeAligner(sampling_freq=sampling_freq, tolerance_ratio=1.5)
        aligned_frames = aligner.align_topics(topic_data)[:-1]  # 末帧间隔不一定满 1/30 秒

        episodes = self.create_episodes(aligned_frames)
        total = len(episodes)
        self.log.info(f"共 {total} 个 episodes")

        episodes_processed = []
        for idx, episode in enumerate(episodes):
            if not episode["frames"]:
                self.log.info(f"跳过 Episode {idx + 1}/{total} 此episode没有数据...")
                continue
            self.log.info(f"处理 Episode {idx + 1}/{total} ...")
            processed = self.process_episode(episode["frames"], idx)
            processed["description"] = episode["description"]
            episodes_processed.append(processed)
        if not episodes_processed:
            raise FatalError("没有可导出的 episode（没有配置的 state/action/image 话题）")
        return episodes_processed


# ================================================================ 转换纯函数
def convert(bucket_name, object_name, deviceid, fileid, tasktype, log) -> dict:
    """mcap -> LeRobot/HDF5，产物 tar.gz 上传，返回 {"objectKey", "position"}。"""
    log.info(f"开始转换：{bucket_name}/{object_name}。机器人设备：{deviceid}")
    local = _download(bucket_name, object_name)

    marks = _load_marks(fileid)
    config = _load_robot_config(deviceid)
    if not config.get("state_topic"):
        log.info("没有配置state topic, 默认使用包含joint_states的主题")
    if not config.get("action_topic"):
        log.info("没有配置action topic, 默认使用包含joint_cmd的主题")
    config["task_info"] = {"task": _load_task_desc(fileid), "marks": marks}

    mcap_path = Path(to_mcap(local))
    mdp = McapDataProcess(str(mcap_path), config, marks, log)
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
        raise FatalError(f"不支持的任务类型: {tasktype}")

    log.info(f"开始上传：{output_dir}")
    result = _upload_tarball(bucket_name, object_name, output_dir, subname)
    log.info(f"已上传数据集：{bucket_name}/{result['objectKey']}")
    return result


# ================================================================ Job
class ConvertJob(Job):
    """mcap -> LeRobot/HDF5，产物 tar.gz 上传，返回 {"objectKey", "position"}。"""
    job_type = JobType.CONVERT
    max_running = 1
    lease_seconds = 3600 * 6

    def run(self, job, log):
        params = job.get("jobParams") or {}
        bucket = params.get("bucket")
        breakpoint()
        # normalize 成功后会把 mcapObjectKey 回填进来
        object_key = params.get("mcapObjectKey") or params.get("objectKey")
        if not bucket or not object_key:
            raise FatalError("任务参数缺少 bucket / objectKey")

        task_type = int(params.get("taskType") or int(TaskType.LEROBOT))
        try:
            result = convert(
                bucket_name=bucket,
                object_name=object_key,
                deviceid=params.get("deviceId"),
                fileid=job.get("mdDatalistId"),
                tasktype=task_type,
                log=log,
            )
        except FileNotFoundError as e:
            raise SoftError(f"源文件不存在：{e}") from e
        except (SoftError, FatalError):
            raise
        except ValueError as e:
            raise FatalError(str(e)) from e

        log.info(f"转换完成：{bucket}/{result['objectKey']}")
        return result
