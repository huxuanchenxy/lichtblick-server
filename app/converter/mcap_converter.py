#!/usr/bin/env python3
"""
MCAP to LeRobot Dataset Converter
将 MCAP 文件转换为 LeRobot 数据集格式
"""

import os
import json
import struct
import numpy as np
import pandas as pd
from pathlib import Path
from typing import Dict, List, Any, Tuple
from dataclasses import dataclass, asdict
from datetime import datetime
import cv2
from io import BytesIO
import logging
import shutil
import re

# MCAP 相关库
from mcap.reader import make_reader
from mcap_ros2.decoder import DecoderFactory

from mcap_ros1.decoder import DecoderFactory as ROS1DecoderFactory
from mcap_ros2.decoder import DecoderFactory as ROS2DecoderFactory

from app.constants import TopicType
from app.utils.memory_log import MemoryLog
from app.repos import OtherRepo
from app.constants import ConvertStatus, TaskType
# from .download import download_file, upload_file, get_cache_path
from app.utils.download_minio import download_file_width_cache, upload_file
from app.utils.utils import create_annotation_json, create_robot_config
from .Lerobot_saver import LerobotSaver
from .Hdf5_saver import Hdf5Saver
from .time_aligner import TimeAligner
from app.utils.ros_bag import bag_to_mcap

repoOther = OtherRepo()

def get_message_type(msg):
    """从 schema.name 提取纯消息类型名"""
    if msg is None:
        return None
    
    # 按斜杠分割，取最后一部分
    full_name = type(msg).__name__
    if "__" in full_name:
        type_name = full_name.split('__')[-1]
    else:
        type_name = full_name.split('.')[-1]
    
    return type_name

def decode_image(msg):
    """将 Image 或 CompressedImage 解码为 numpy 数组 (BGR格式)"""
    
    # 处理 CompressedImage
    if hasattr(msg, 'format') and hasattr(msg, 'data'):
        # 压缩图像：直接解码
        img_array = np.frombuffer(msg.data, dtype=np.uint8)
        img_bgr = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
        return img_bgr
    
    # 处理 Image
    elif hasattr(msg, 'encoding') and hasattr(msg, 'height'):
        # 原始图像：根据编码格式转换
        img_array = np.frombuffer(msg.data, dtype=np.uint8)
        
        # 根据编码格式 reshape
        if msg.encoding == 'rgb8':
            img = img_array.reshape(msg.height, msg.width, 3)
            img_bgr = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
        elif msg.encoding == 'bgr8':
            img_bgr = img_array.reshape(msg.height, msg.width, 3)
        elif msg.encoding == 'mono8':
            img_bgr = img_array.reshape(msg.height, msg.width)
        elif msg.encoding == '16UC1':
            # img_bgr = img_array.reshape(msg.height, msg.width, 2)
            img_16u = np.frombuffer(msg.data, dtype=np.uint16).reshape(msg.height, msg.width)
            # 转为8位显示
            img_8u = (img_16u >> 8).astype(np.uint8)  # 取高8位
            img_bgr = cv2.cvtColor(img_8u, cv2.COLOR_GRAY2BGR)
        else:
            return None
        
        return img_bgr
    
    else:
        raise TypeError(f"不支持的消息类型: {type(msg)}")

def extract_feature_common(msg, field, names, features):
    value = getattr(msg, field)
    if len(value) > 0:
        features[field] = {
            "dtype": "float32",
            "shape": [len(value)],
            "names": names
        }
def extract_ros2_field(msg, field_path: str):
        fields = field_path.split('.')
        current = msg
        for field in fields:
            if hasattr(current, field):
                current = getattr(current, field)
            else:
                return None
        return current
    
def extract_data_common(msg, fields):
    data = {}
    for field in fields.keys():
        values = extract_ros2_field(msg, field)
        if values and len(values) > 0:
            data[field] = np.array(values, dtype=np.float32)
            # data[key] = np.full(len(joint_names), np.nan, dtype=np.float32)
    return data

def extract_feature_PoseStamped(features):
    # 提取位置
    features['position'] = {
        "dtype": "float32",
        "shape": [3],
        "names": ['x', 'y', 'z']
    }
    # 提取四元数
    features['orientation'] = {
        "dtype": "float32",
        "shape": [4],
        "names": ['qx', 'qy', 'qz', 'qw']
    }
    
    return features

def extract_data_PoseStamped(msg):
    data = {}
    # 提取位置
    position = msg.pose.position
    values = [position.x, position.y, position.z]
    data['position'] = np.array(values, dtype=np.float32)

    # 提取四元数
    orientation = msg.pose.orientation
    values = [orientation.x, orientation.y, orientation.z, orientation.w]
    data['orientation'] = np.array(values, dtype=np.float32)

    return data

def extract_feature_TwistStamped(features):
    features['linear'] = {
        "dtype": "float32",
        "shape": [3],
        "names": ['vx', 'vy', 'vz']
    }
    
    # 2. 提取角速度 (angular velocity)
    features['angular'] = {
        "dtype": "float32",
        "shape": [3],
        "names": ['wx', 'wy', 'wz']
    }

def extract_data_TwistStamped(msg):
    data = {}
    # 线性速度
    linear = msg.twist.linear
    values = [linear.x, linear.y, linear.z]
    data['linear'] = np.array(values, dtype=np.float32)

    # 提取角速度
    angular = msg.twist.angular
    values = [angular.x, angular.y, angular.z]
    data['angular'] = np.array(values, dtype=np.float32)

    return data


class McapDataProcess:
    def __init__(self, 
                 mcap_path: str, robot_config: Dict[str, Any], marks, log):
        self.mcap_path = mcap_path
        self.config = robot_config
        self.marks = marks
        self.log = log
    
    def get_topic_type_feature(self, topic_name, msg):
        """
        判断topic类型，0: 未知， 1: state, 2: action, 3: image
        """
        topic_type = TopicType.UNKONWN
        state_topic = self.config.get('state_topic', [])
        if len(state_topic) == 0:
            find = re.search("joint_states", topic_name, re.IGNORECASE)
            if find:
                topic_type = TopicType.STATE
        else:
            exists = any(item['name'] == topic_name for item in state_topic)
            if exists:
                topic_type = TopicType.STATE
        
        action_topic = self.config.get('action_topic', [])    
        if len(action_topic) == 0:
            find = re.search("joint_cmd", topic_name, re.IGNORECASE)
            if find:
                topic_type = TopicType.ACTION
        else:
            exists = any(item['name'] == topic_name for item in action_topic)
            if exists:
                topic_type = TopicType.ACTION

        msg_type = get_message_type(msg)
        if msg_type in ['CompressedImage', "Image"] :
            topic_type = TopicType.IMAGE
        
        features = {}
        if topic_type == TopicType.UNKONWN:
            self.log.info(f"不导出主题{topic_name}")
            return (topic_type, features)
        if msg_type == 'JointState':
            names = msg.name

            extract_feature_common(msg, "position", names, features)
            # extract_feature_common(msg, "velocity", names, features)
            # extract_feature_common(msg, "effort", names, features)

        elif msg_type == 'JointTrajectory':
            names = msg.joint_names
            msg = msg.points[0]
            extract_feature_common(msg, "positions", names, features)
            # extract_feature_common(msg, "velocities", names, features)
            # extract_feature_common(msg, "accelerations", names, features)
            # extract_feature_common(msg, "effort", names, features)
        elif msg_type == 'PoseStamped':
            extract_feature_PoseStamped(features)
        elif msg_type == 'TwistStamped':
            extract_feature_TwistStamped(features)
        elif msg_type in ['CompressedImage', "Image"] :
            img = decode_image(msg)
            if img is not None:
                h, w, c = img.shape
                w = self.config.get('image_width', 640)
                h = self.config.get('image_height', 480)
                features["image"] = {
                    "dtype": "video",
                    "shape": [h, w, c],  # 默认尺寸
                    "names": ["height", "width", "channels"],
                    "info": None
                }
        else:
            self.log.info(f"不支持消息类型：{msg_type}。不导出主题{topic_name}")
        return (topic_type, features)

    def read_mcap_file(self) -> Dict[str, List]:
        with open(self.mcap_path, "rb") as f:
            data = f.read()
        reader = make_reader(BytesIO(data), decoder_factories=[ROS2DecoderFactory(), ROS1DecoderFactory()])
        
        topic_data = {}
        topic_feature = {}
        topic_skip = {}
        for schema, channel, message, ros_msg in reader.iter_decoded_messages():
            # print(f"{channel.topic} {schema.name} [{message.log_time}]: {ros_msg}")
            topic_name = channel.topic
            if topic_name in topic_skip:
                continue
            if topic_name not in topic_data:
                topic_type, feature = self.get_topic_type_feature(topic_name, ros_msg)
                if topic_type != TopicType.UNKONWN and feature :
                    topic_data[topic_name] = []
                    topic_feature[topic_name] = {
                        "type": topic_type,
                        "feature": feature
                    }
                else:
                    topic_skip[topic_name] = True
                    continue
            # # 过滤未知的消息
            # if topic_name not in topic_data:
            #     continue

            # 存储消息和时间戳
            timestamp_sec = message.log_time / 1e9  # 纳秒转秒
            topic_data[topic_name].append({
                'timestamp': timestamp_sec,
                'data': ros_msg
            })
        self.topic_feature = topic_feature
        return topic_data
    
    def align_timestamps(self, topic_data: Dict[str, List]) -> List[Dict]:
        """
        对齐不同 topic 的时间戳
        
        找到公共时间窗口，按最小时间步长插值
        
        Returns:
            aligned_frames: 对齐后的帧列表，每帧包含各 topic 的对应数据
        """
        self.log.info("正在对齐时间戳...")
        
        # 获取所有 topic 的时间戳列表
        timestamps_dict = {}
        for topic, msgs in topic_data.items():
            timestamps_dict[topic] = [m['timestamp'] for m in msgs]

        # 打印时间
        for key, values in timestamps_dict.items():
            start = datetime.fromtimestamp(values[0])
            end = datetime.fromtimestamp(values[-1])
            print(f"topic:{key}, 最小时间：{start}， 最大时间：{end}")
        
        # 找出公共时间范围
        all_timestamps = []
        for timestamps in timestamps_dict.values():
            if timestamps:
                all_timestamps.extend(timestamps)
        
        if not all_timestamps:
            return []
        
        # 使用最小时间步长作为采样间隔
        min_time = max(min(ts) for ts in timestamps_dict.values() if ts)
        max_time = min(max(ts) for ts in timestamps_dict.values() if ts)
        min_time_f = datetime.fromtimestamp(min_time)
        max_time_f = datetime.fromtimestamp(max_time)
        print(f"最小时间：{min_time_f}， 最大时间：{max_time_f}")

        
        # 找出最小的采样间隔
        sampling_freq = self.config.get('sampling_freq', 30)  # 默认 30 Hz
        time_step = 1.0 / sampling_freq
        
        # 生成对齐的时间戳
        aligned_timestamps = np.arange(min_time, max_time, time_step)
        
        aligned_frames = []
        for timestamp in aligned_timestamps:
            frame = {'timestamp': timestamp}
            
            for topic, msgs in topic_data.items():
                # 找到最近的消息
                if not msgs:
                    continue
                
                # 二分查找最近的消息
                times = np.array([m['timestamp'] for m in msgs])
                idx = np.argmin(np.abs(times - timestamp))
                
                # 如果时间差小于阈值，则使用该消息
                if abs(times[idx] - timestamp) < time_step:
                    frame[topic] = msgs[idx]['data']

            
            aligned_frames.append(frame)
        
        self.log.info(f"对齐后得到 {len(aligned_frames)} 帧")
        return aligned_frames
    
    def create_episodes(self, aligned_frames: List[Dict]):
        episodes = self.marks or []
        if len(episodes) == 0:
            starttime = aligned_frames[0]["timestamp"]
            endtime = aligned_frames[-1]["timestamp"]
            episodes.append({
                "description": "",
                "starttime": starttime,
                "endtime": endtime,
                "frames": []
            })
        for i, frame in enumerate(aligned_frames):
            for item in episodes:
                if item['starttime'] <= frame['timestamp'] <= item['endtime']:
                    item['frames'].append(frame)
        
        return episodes

    def extract_ros2_field1(self, msg, field_path: str):
        fields = field_path.split('.')
        current = msg
        for field in fields:
            if hasattr(current, field):
                current = getattr(current, field)
            else:
                return None
        return current
    
    def parse_message1(self, msg, feature) -> np.ndarray:
        data = {}
        for field in feature.keys():
            values = self.extract_ros2_field(msg, field)
            if values and len(values) > 0:
                data[field] = np.array(values, dtype=np.float32)
                # data[key] = np.full(len(joint_names), np.nan, dtype=np.float32)
        return data
    
        
    def extract_compressed_image(self, msg, width, height) -> np.ndarray:
        img_bgr = decode_image(msg)
        if img_bgr is None:
            format = getattr(msg, 'encoding', None) or getattr(msg, 'format', '')
            self.log.info(f"图像解码失败，format: {format}")
            return None
        
        h, w = img_bgr.shape[:2]
        if width > 0 and height > 0 and (w, h) != (width, height):
            img_bgr = cv2.resize(img_bgr, (width, height))
        # # 4. 编码为 JPEG 用于存储（统一格式便于 v3.0 视频合并）
        _, jpeg_data = cv2.imencode('.jpg', img_bgr, [cv2.IMWRITE_JPEG_QUALITY, 90])
        return jpeg_data
    
    def process_episode(self, episode_frames: List[Dict], episode_idx: int):
        """
        处理单个 episode，提取状态、动作和图像
        
        Returns:
            Episode 对象
        """
        timestamps = []
        images_dict = {}
        data_dict = {}
        for frame in episode_frames:
            timestamps.append(frame['timestamp'])

            for topic, msg in frame.items():
                topic_feature = self.topic_feature.get(topic)
                
                if not topic_feature:
                    continue
                
                if topic_feature["type"] == TopicType.IMAGE:
                    if topic not in images_dict:
                        images_dict[topic] = []
                    width = self.config.get('image_width', 640)
                    height = self.config.get('image_height', 480)
                    img = self.extract_compressed_image(msg, width, height)
                    images_dict[topic].append(img)
                else:
                    if topic not in data_dict:
                        data_dict[topic] = []

                    msg_type = get_message_type(msg)
                    data = None
                    if msg_type == 'JointState':
                        fields = topic_feature["feature"]
                        data = extract_data_common(msg, fields)
                    elif msg_type == 'JointTrajectory':
                        data = extract_data_common(msg.points[0], fields)
                    elif msg_type == "PoseStamped":
                        data = extract_data_PoseStamped(msg)
                    elif msg_type == 'TwistStamped':
                        data = extract_data_TwistStamped(msg)
                    data_dict[topic].append(data)

        
        return {
            "index": episode_idx,
            "timestamps": timestamps,
            "data": data_dict,
            "images": images_dict
        }
    
    def process(self):
        # 1. 读取 MCAP 文件
        topic_data = self.read_mcap_file()

        sampling_freq = self.config.get('sampling_freq', 30)  # 默认 30 Hz
        aligner = TimeAligner(
            sampling_freq=sampling_freq,      # 目标频率30Hz
            tolerance_ratio=1.5      # 容差为步长的1.5倍
        )
        
        aligned_frames = aligner.align_topics(topic_data)
        # 删除最后一帧数据，不一定刚好间隔1/30秒 
        aligned_frames = aligned_frames[:-1]
        
        # 3. 创建episode
        episodes = self.create_episodes(aligned_frames)
        total = len(episodes)
        self.log.info(f"共 {total} 个 episodes")
        # 4. 处理每个 episode
        episodes_processed = []
        
        for idx, episode in enumerate(episodes):
            episode_frames = episode['frames']
            description = episode["description"]
            if len(episode_frames) == 0:
                self.log.info(f"跳过 Episode {idx + 1}/{total} 此episode没有数据...")
                continue
            self.log.info(f"处理 Episode {idx + 1}/{total} ...")
            episode_processed = self.process_episode(episode_frames, idx)
            episode_processed["description"] = description
            episodes_processed.append(episode_processed)
        return episodes_processed

def convert(bucket_name, object_name, deviceid, fileid, tasktype,
            log, userid=None, persist=None) -> dict:
    """转换纯函数：mcap -> LeRobot/HDF5，并把产物上传回 MinIO。

    参数:
        bucket_name/object_name: 输入对象（.bag 会自动先转 mcap）
        deviceid: 机器人配置（t_shebei 里查 topic 映射）
        fileid: t_datalist.datalistId，用于取标注 episode
        tasktype: TaskType.LEROBOT / HDF5
        persist: 可选回调 persist(userid, fileid, tasktype, position)，
                 用于写 t_zhuanhuanliebiao；Job 场景下默认传 None（不落老表）
    返回:
        {"objectKey": <上传后的对象名>, "position": <预签名 JSON 字符串>}
    失败直接抛异常，不写任何状态表。
    """
    log.info(f"开始转换：{bucket_name}/{object_name}。机器人设备：{deviceid}")
    file_path = download_file_width_cache(bucket_name, object_name)

    annotation = create_annotation_json(fileid)
    marks = []
    for mark in annotation["marks"]:
        description = mark["description"]
        starttime = mark["start_timestamp"]
        endtime = mark["end_timestamp"]
        if starttime and endtime:
            marks.append({
                "description": description,
                "starttime": float(starttime),
                "endtime": float(endtime),
                "frames": []
            })

    config = create_robot_config(deviceid)
    if not config.get('state_topic'):
        log.info("没有配置state topic, 默认使用包含joint_states的主题")
    if not config.get('action_topic'):
        log.info("没有配置action topic, 默认使用包含joint_cmd的主题")

    config["task_info"] = {
        "task": annotation["task"],
        "marks": marks
    }

    file_path = Path(bag_to_mcap(file_path))

    mdp = McapDataProcess(str(file_path), config, marks, log)
    data_processed = mdp.process()
    config["feature"] = mdp.topic_feature
    file_name = file_path.stem
    output_dir = file_path.parent / file_name

    if tasktype == TaskType.LEROBOT:
        LerobotSaver(data_processed, output_dir, config).save()
        subname = "lerobot"
    elif tasktype == TaskType.HDF5:
        Hdf5Saver(data_processed, output_dir, config).save()
        subname = "hdf5"
    else:
        raise ValueError(f"不支持的任务类型: {tasktype}")

    log.info(f"开始上传：{output_dir}")
    parent = Path(object_name).parent.as_posix()
    now = datetime.now().strftime("%Y%m%d_%H%M%S")
    new_object_name = f"{parent}/{Path(object_name).stem}-{subname}-{now}.tar.gz"
    position = upload_file(bucket_name, new_object_name, output_dir)

    if persist:
        persist(userid, fileid, tasktype, position)

    log.info(f"任务完成：{bucket_name}/{new_object_name}")
    return {"objectKey": new_object_name, "position": position}


def mcap_convert(params):
    fileid = params["fileid"]
    userid = params["userid"]
    taskid = params["taskid"]
    log = MemoryLog()
    try:
        # 任务状态 1 未开始 2 已开始 3 任务完成 4 失败
        repoOther.update_task_status(taskid, ConvertStatus.PROCESSING);
        convert(
            bucket_name=params["bucket_name"],
            object_name=params["object_name"],
            deviceid=params["deviceid"],
            fileid=fileid,
            tasktype=params["tasktype"],
            log=log,
            userid=userid,
            persist=repoOther.insert_converted_file,
        )
        repoOther.update_task_status(taskid, ConvertStatus.SUCCESS);
    except Exception as e:
        log.info(f"转换失败：{e}")
        repoOther.update_task_status(taskid, ConvertStatus.FAILED);
    finally:
        repoOther.insert_log(taskid, log.get_logs())

