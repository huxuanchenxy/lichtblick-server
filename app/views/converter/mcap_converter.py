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

# MCAP 相关库
from mcap.reader import make_reader
from mcap_ros2.decoder import DecoderFactory

from mcap_ros1.decoder import DecoderFactory as ROS1DecoderFactory
from mcap_ros2.decoder import DecoderFactory as ROS2DecoderFactory

from app.repos import OtherRepo
from .download import download_file, upload_file, get_cache_path
from ..utils import create_annotation_json, create_robot_config
from .Lerobot_saver import LerobotSaver
from .Hdf5_saver import Hdf5Saver
from .time_aligner import TimeAligner

repoOther = OtherRepo()

@dataclass
class Episode:
    """单个 episode 的数据"""
    index: int
    timestamps: List[float]
    states: List[np.ndarray]      # 状态向量 (关节角度等)
    actions: List[np.ndarray]     # 动作向量
    images: Dict[str, List[np.ndarray]]  # 多相机图像

def get_message_type(msg):
    """从 schema.name 提取纯消息类型名"""
    if msg is None:
        return None
    
    # 按斜杠分割，取最后一部分
    full_name = type(msg).__name__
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
        else:
            return None
        
        return img_bgr
    
    else:
        raise TypeError(f"不支持的消息类型: {type(msg)}")

def extract_feature_field(msg, field, names, features):
    value = getattr(msg, field)
    if len(value) > 0:
        features[field] = {
            "dtype": "float32",
            "shape": [len(value)],
            "names": names
        }
def extract_feature(msg, config):
    msg_type = get_message_type(msg)
    features = {}
    if msg_type == 'JointState':
        names = msg.name

        extract_feature_field(msg, "position", names, features)
        extract_feature_field(msg, "velocity", names, features)
        extract_feature_field(msg, "effort", names, features)

    elif msg_type == 'JointTrajectory':
        names = msg.joint_names
        msg = msg.points[0]
        extract_feature_field(msg, "positions", names, features)
        extract_feature_field(msg, "velocities", names, features)
        extract_feature_field(msg, "accelerations", names, features)
        extract_feature_field(msg, "effort", names, features)
        # breakpoint()
        # duration = msg.time_from_start
        # total_seconds = duration.sec + duration.nanosec / 1e9
        # features["time_from_start"] = {
        #     "dtype": "float32",
        #     "shape": [1]
        # }
        
    elif msg_type in ['CompressedImage', "Image"] :
        img = decode_image(msg)
        if img is not None:
            h, w, c = img.shape
            w = config.get('image_width', 640)
            h = config.get('image_height', 480)
            features["image"] = {
                "dtype": "image",
                "shape": [h, w, c],  # 默认尺寸
                "info": None
            }
    return features
    
class McapDataProcess:
    def __init__(self, 
                 mcap_path: str, robot_config: Dict[str, Any], marks):
        self.mcap_path = mcap_path
        self.config = robot_config
        self.marks = marks
    
    def read_mcap_file(self) -> Dict[str, List]:
        with open(self.mcap_path, "rb") as f:
            data = f.read()
        reader = make_reader(BytesIO(data), decoder_factories=[ROS2DecoderFactory(), ROS1DecoderFactory()])
        
        # topics = []
        # state_topic = self.config.get('state_topic')
        # topics.append(state_topic)
        # action_topic = self.config.get('action_topic')
        # topics.append(action_topic)
        # for camera in self.config.get('cameras', []):
        #     camera_topic = camera['topic']
        #     topics.append(camera_topic)
        topic_data = {}
        self.topic_feature = {}
        for schema, channel, message, ros_msg in reader.iter_decoded_messages():
            # print(f"{channel.topic} {schema.name} [{message.log_time}]: {ros_msg}")
            topic_name = channel.topic
            # if topic_name not in topics:
            #     continue
            if topic_name not in topic_data:
                topic_data[topic_name] = []
                self.topic_feature[topic_name] = extract_feature(ros_msg, self.config)
            
            # 存储消息和时间戳
            timestamp_sec = message.log_time / 1e9  # 纳秒转秒
            # ros_msg["messageType"] = msg_type
            topic_data[topic_name].append({
                'timestamp': timestamp_sec,
                'data': ros_msg
            })
        breakpoint()
        return topic_data
    
    def align_timestamps(self, topic_data: Dict[str, List]) -> List[Dict]:
        """
        对齐不同 topic 的时间戳
        
        找到公共时间窗口，按最小时间步长插值
        
        Returns:
            aligned_frames: 对齐后的帧列表，每帧包含各 topic 的对应数据
        """
        logging.info("正在对齐时间戳...")
        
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
        
        logging.info(f"对齐后得到 {len(aligned_frames)} 帧")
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

    def extract_ros2_field(self, msg, field_path: str):
        """
        从 ROS 2 消息中提取嵌套字段
        
        Args:
            msg: ROS 2 消息对象
            field_path: 字段路径，如 "position" 或 "angular.position"
        
        Returns:
            字段值
        """
        fields = field_path.split('.')
        current = msg
        for field in fields:
            if hasattr(current, field):
                current = getattr(current, field)
            else:
                return None
        return current
    
    def parse_message2(self, msg, prefix) -> np.ndarray:
        msg_type = get_message_type(msg)
        data = {}
        if msg_type == 'JointState':
            data['names'] = msg.name
            key = f"{prefix}"
            data[key] = np.array(msg.position, dtype=np.float32)
            if len(msg.velocity) > 0:
                key = f"{prefix}.velocity"
                data[key] = np.array(msg.velocity, dtype=np.float32)
            if len(msg.effort) > 0:
                key = f"{prefix}.effort"
                data[key] = np.array(msg.effort, dtype=np.float32)
            
        elif msg_type == 'JointTrajectory':
            joint_names = msg.joint_names
            data[f"{prefix}.joint_names"] = joint_names
            fields = ["positions", "velocities", "accelerations", "effort"]
            if len(msg.points) > 0:
                point = msg.points[0]
                data['names'] = msg.joint_names
                key = f"{prefix}"
                data[key] = np.array(msg.positions, dtype=np.float32)
                
                if len(msg.velocities) > 0:
                    key = f"{prefix}.velocity"
                    data[key] = np.array(msg.velocities, dtype=np.float32)
                if len(msg.accelerations) > 0:
                    key = f"{prefix}.acceleration"
                    data[key] = np.array(msg.accelerations, dtype=np.float32)
                if len(msg.effort) > 0:
                    key = f"{prefix}.effort"
                    data[key] = np.array(msg.effort, dtype=np.float32)
        else:
            # 尝试直接提取数字值
            logging.error(f"未能解析消息类型{msg_type}")
        
        return data
    

    def parse_message(self, msg, feature) -> np.ndarray:
        msg_type = get_message_type(msg)
        data = {}
        if msg_type == 'JointTrajectory':
            msg = msg.points[0]
        if hasattr(msg, 'points'):
            # msg = getattr(msg, field)
            msg = msg.points[0]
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
            logging.info(f"图像解码失败，format: {format}")
            return None
        
        h, w = img_bgr.shape[:2]
        if width > 0 and height > 0 and (w, h) != (width, height):
            img_bgr = cv2.resize(img_bgr, (width, height))
        # # 4. 编码为 JPEG 用于存储（统一格式便于 v3.0 视频合并）
        _, jpeg_data = cv2.imencode('.jpg', img_bgr, [cv2.IMWRITE_JPEG_QUALITY, 90])
        return jpeg_data
    
    def process_episode(self, episode_frames: List[Dict], episode_idx: int) -> Episode:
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
                
                if "image" in topic_feature:
                    if topic not in images_dict:
                        images_dict[topic] = []
                    width = self.config.get('image_width', 640)
                    height = self.config.get('image_height', 480)
                    img = self.extract_compressed_image(msg, width, height)
                    images_dict[topic].append(img)
                else:
                    if topic not in data_dict:
                        data_dict[topic] = []
                    data = self.parse_message(msg, topic_feature)
                    data_dict[topic].append(data)
        
        return {
            "index": episode_idx,
            "timestamps": timestamps,
            "data": data_dict,
            "images": images_dict
        }
        # return Episode(
        #     index=episode_idx,
        #     timestamps=timestamps,
        #     states=states,
        #     actions=actions,
        #     images=images_dict
        # )

    def process_episode1(self, episode_frames: List[Dict], episode_idx: int) -> Episode:
        """
        处理单个 episode，提取状态、动作和图像
        
        Returns:
            Episode 对象
        """
        timestamps = []
        states = []
        actions = []
        images_dict = {}
        
        # 初始化图像字典
        for camera in self.config.get('cameras', []):
            images_dict[camera['name']] = []
        for frame in episode_frames:
            timestamps.append(frame['timestamp'])
            # 提取状态
            state_topic = self.config.get('state_topic')
            
            if state_topic and state_topic in frame:
                topic_feature = self.topic_feature.get()
                state_msg = frame[state_topic]
                state = self.parse_message(state_msg, "observation.state")
                states.append(state)
            
            # 提取动作
            action_topic = self.config.get('action_topic')
            action_msg_type = self.config.get('action_msg_type')
            action_msg_fields = self.config.get('action_msg_fields', [])
            if action_topic and action_topic in frame:
                action_msg = frame[action_topic]
                action = self.parse_message(action_msg, "action")
                actions.append(action)
            
            # 提取图像
            for camera in self.config.get('cameras', []):
                camera_topic = camera['topic']
                width = self.config.get('image_width', 0)
                height = self.config.get('image_height', 0)
                if camera_topic in frame:
                    img_msg = frame[camera_topic]
                    # img = self.extract_image(img_msg, camera.get('encoding', 'rgb8'))
                    img = self.extract_compressed_image(img_msg, width, height)
                    if img is not None:
                        images_dict[camera['name']].append(img)
        
        # # 保持数组长度一致（删除不足的部分）
        # min_len = min(len(timestamps), len(states), len(actions))
        # if min_len < len(timestamps):
        #     timestamps = timestamps[:min_len]
        #     states = states[:min_len]
        #     actions = actions[:min_len]
        #     for cam_name in images_dict:
        #         images_dict[cam_name] = images_dict[cam_name][:min_len]
        
        return Episode(
            index=episode_idx,
            timestamps=timestamps,
            states=states,
            actions=actions,
            images=images_dict
        )
    
    def process(self):
        # 1. 读取 MCAP 文件
        topic_data = self.read_mcap_file()
        state_topic = self.config.get('state_topic')
        action_topic = self.config.get('action_topic')
        if state_topic not in topic_data or action_topic not in topic_data:
            raise ValueError(f"不包含状态{state_topic}或行为{action_topic}")

        # 2. 帧对齐
        # aligned_frames = self.align_timestamps(topic_data)

        sampling_freq = self.config.get('sampling_freq', 30)  # 默认 30 Hz
        aligner = TimeAligner(
            sampling_freq=sampling_freq,      # 目标频率30Hz
            tolerance_ratio=1.5      # 容差为步长的1.5倍
        )
        
        aligned_frames = aligner.align_topics(topic_data)
        
        # 3. 创建episode
        episodes = self.create_episodes(aligned_frames)
        total = len(episodes)
        logging.info(f"共 {total} 个 episodes")
        # 4. 处理每个 episode
        episodes_processed = []
        for idx, episode in enumerate(episodes):
            episode_frames = episode['frames']
            if len(episode_frames) == 0:
                logging.info(f"跳过 Episode {idx + 1}/{total} 此episode没有数据...")
                continue
            logging.info(f"处理 Episode {idx + 1}/{total} ...")
            episode_processed = self.process_episode(episode_frames, idx)
            episodes_processed.append(episode_processed)
        return episodes_processed

def mcap_convert(params):
    fileid = params["fileid"]
    userid = params["userid"]
    taskid = params["taskid"]
    deviceid = params["deviceid"]
    bucket_name = params["bucket_name"]
    object_name = params["object_name"]
    tasktype = params["tasktype"]
    
    # 任务状态 1 未开始 2 已开始 3 任务完成 4 失败
    repoOther.update_task_status(taskid, 2);
    file_path = get_cache_path(bucket_name, object_name)
    
    if not file_path.exists():
        logging.info(f"开始下载：{file_path}")
        download_file(bucket_name, object_name)
    
    if not file_path.exists() :
        logging.info(f"下载失败：{file_path}")
        repoOther.update_task_status(taskid, 4);
        return
    
    logging.info(f"开始转换：{file_path}")
    try:
        annotation = create_annotation_json(fileid)
        marks = []
        for mark in annotation["marks"]:
            description = mark["description"]
            starttime = mark["start_timestamp"]
            endtime = mark["end_timestamp"]
            if starttime and endtime:
                starttime = float(starttime)
                endtime = float(endtime)
                marks.append({
                    "description": description,
                    "starttime": starttime,
                    "endtime": endtime,
                    "frames": []
                })
        # 创建机器人配置
        # breakpoint()
        config = create_robot_config(deviceid)
        
        config["task_info"] = {
            "task": annotation["task"],
            "marks": marks
        }

        mdp = McapDataProcess(file_path, config, marks)
        data_processed = mdp.process()
        config["feature"] = mdp.topic_feature
        file_name = file_path.stem
        output_dir = file_path.parent / file_name
        if tasktype == 2:
            lerobot = LerobotSaver(data_processed, output_dir, config)
            lerobot.save()
        elif tasktype == 3:
            hdf5 = Hdf5Saver(data_processed, output_dir, config)
            hdf5.save()
    except Exception as e:
        repoOther.update_task_status(taskid, 4);
        logging.info(f"转换失败{file_path}. {e}")
        return
    # 上传
    logging.info(f"开始上传：{file_path}")
    
    position = upload_file(bucket_name, output_dir, file_name)
    repoOther.update_task_status(taskid, 3);
    repoOther.insert_converted_file(userid, fileid, 2, position)
    logging.info(f"任务完成：{file_path}")

