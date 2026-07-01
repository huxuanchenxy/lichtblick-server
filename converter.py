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

# MCAP 相关库
from mcap.reader import make_reader
from mcap_ros2.decoder import DecoderFactory
# from rclpy.serialization import deserialize_message
# from rosidl_runtime_py.utilities import get_message_interface

# LeRobot 使用的库
# import torch
# from torchvision import transforms
# from PIL import Image

@dataclass
class Episode:
    """单个 episode 的数据"""
    index: int
    timestamps: List[float]
    states: List[np.ndarray]      # 状态向量 (关节角度等)
    actions: List[np.ndarray]     # 动作向量
    images: Dict[str, List[np.ndarray]]  # 多相机图像

class McapToLeRobot:
    def __init__(self, 
                 mcap_path: str,
                 output_dir: str,
                 robot_config: Dict[str, Any]):
        """
        初始化转换器
        
        Args:
            mcap_path: MCAP 文件路径
            output_dir: 输出目录
            robot_config: 机器人配置，包含 topic 映射关系
        """
        self.mcap_path = mcap_path
        self.output_dir = Path(output_dir)
        self.config = robot_config
        
        # 创建输出目录结构
        self.output_dir.mkdir(parents=True, exist_ok=True)
        (self.output_dir / "data").mkdir(exist_ok=True)
        (self.output_dir / "meta").mkdir(exist_ok=True)
        (self.output_dir / "videos").mkdir(exist_ok=True)
        
        # 存储提取的数据
        self.episodes = []
        self.current_episode = None
        self.start_timestamp = None
        
    def read_mcap_file(self) -> Dict[str, List]:
        """
        读取 MCAP 文件并提取 ROS 2 消息
        
        Returns:
            topic_data: {topic_name: [message1, message2, ...]}
        """
        print(f"正在读取 MCAP 文件: {self.mcap_path}")
        
        # 创建读取器
        with open(self.mcap_path, "rb") as f:
            reader = make_reader(f, decoder_factories=[DecoderFactory()])
            topic_data = {}
            for schema, channel, message, ros_msg in reader.iter_decoded_messages():
                # print(f"{channel.topic} {schema.name} [{message.log_time}]: {ros_msg}")
                topic_name = channel.topic
                if topic_name not in topic_data:
                    topic_data[topic_name] = []
                
                # 存储消息和时间戳
                timestamp_sec = message.log_time / 1e9  # 纳秒转秒
                topic_data[topic_name].append({
                    'timestamp': timestamp_sec,
                    'data': ros_msg
                })
        return topic_data
    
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
    
    def parse_message(self, msg, topic_config: Dict) -> np.ndarray:
        """
        根据配置解析 ROS 2 消息为 numpy 数组
        
        Args:
            msg: ROS 2 消息
            topic_config: topic 配置 {'type': 'joint_state', 'fields': ['position']}
        """
        msg_type = topic_config.get('type')
        fields = topic_config.get('fields', [])
        
        if msg_type == 'joint_state':
            # 处理 sensor_msgs/JointState
            data = []
            for field in fields:
                values = self.extract_ros2_field(msg, field)
                if values is not None:
                    if isinstance(values, (list, tuple)):
                        data.extend(values)
                    else:
                        data.append(values)
            return np.array(data, dtype=np.float32)
        
        elif msg_type == 'pose':
            # 处理 geometry_msgs/Pose
            data = []
            for field in fields:
                val = self.extract_ros2_field(msg, field)
                if val is not None:
                    data.append(val)
            return np.array(data, dtype=np.float32)
        
        elif msg_type == 'twist':
            # 处理 geometry_msgs/Twist
            data = []
            for field in fields:
                val = self.extract_ros2_field(msg, field)
                if val is not None:
                    data.append(val)
            return np.array(data, dtype=np.float32)
        
        else:
            # 尝试直接提取数字值
            if hasattr(msg, '__slots__'):
                data = []
                for field in fields:
                    val = self.extract_ros2_field(msg, field)
                    if val is not None:
                        if isinstance(val, (int, float)):
                            data.append(val)
                        elif isinstance(val, (list, tuple)):
                            data.extend(val)
                return np.array(data, dtype=np.float32)
        
        return np.array([])
    
    def parse_compressed_format(self, format_str: str) -> dict:
        """
        解析 sensor_msgs/CompressedImage 的 format 字段
        
        格式示例：
            - "rgb8; jpeg compressed bgr8"  # 彩色 JPEG
            - "mono8; jpeg compressed"      # 灰度 JPEG
            - "rgb8; png compressed rgb8"   # 彩色 PNG
            - "16UC1; compressedDepth png"  # 深度图 PNG
            - "32FC1; compressedDepth rvl"  # 深度图 RVL（Noetic+）
        
        返回:
            {
                'codec': 'jpeg'|'png'|'tiff'|'rvl',
                'raw_encoding': 'rgb8'|'mono8'|'16UC1'|'32FC1',
                'compressed_encoding': 'bgr8'|'rgb8'|None,
                'is_depth': bool
            }
        """
        result = {
            'codec': None,
            'raw_encoding': None,
            'compressed_encoding': None,
            'is_depth': False
        }
        
        # 检测是否是深度图格式 (compressedDepth)
        if 'compressedDepth' in format_str:
            result['is_depth'] = True
            # 格式: "16UC1; compressedDepth png" 或 "32FC1; compressedDepth rvl"
            parts = format_str.split(';')
            if len(parts) >= 1:
                result['raw_encoding'] = parts[0].strip()
            if len(parts) >= 2:
                depth_parts = parts[1].strip().split()
                if len(depth_parts) >= 2:
                    result['codec'] = depth_parts[1]  # 'png' 或 'rvl'
            return result
        
        # 标准 compressed 格式
        # 格式: "rgb8; jpeg compressed bgr8"
        parts = format_str.split(';')
        
        if len(parts) >= 1:
            result['raw_encoding'] = parts[0].strip()
        
        if len(parts) >= 2:
            compressed_parts = parts[1].strip().split()
            if len(compressed_parts) >= 1:
                # 获取压缩算法 (jpeg/png/tiff)
                result['codec'] = compressed_parts[0]
            
            # 获取 compressed encoding（如果有）
            if len(compressed_parts) >= 3 and compressed_parts[1] == 'compressed':
                result['compressed_encoding'] = compressed_parts[2]
        
        return result

    def extract_compressed_image(self, msg) -> np.ndarray:
        """
        从 sensor_msgs/CompressedImage 消息中提取图像数据
        返回 JPEG 编码的字节流（用于存入 LeRobot 视频）
        """
        # 1. 解码 format 字段，获取压缩格式和原始编码
        # format_info = self.parse_compressed_format(msg.format)
        format_info = {
            'codec': msg.format,
            'compressed_encoding': 'rgb8',
        }
        
        # 2. 根据压缩格式解码图像
        if format_info['codec'] == 'jpeg':
            # JPEG 压缩数据：直接用 OpenCV 解码
            img_array = np.frombuffer(msg.data, dtype=np.uint8)
            img_bgr = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
            
        elif format_info['codec'] == 'png':
            # PNG 压缩数据
            img_array = np.frombuffer(msg.data, dtype=np.uint8)
            img_bgr = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
            
        elif format_info['codec'] == 'tiff':
            # TIFF 支持（ROS Noetic+）[citation:5]
            img_array = np.frombuffer(msg.data, dtype=np.uint8)
            img_bgr = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
            
        else:
            print(f"不支持的压缩格式: {format_info['codec']}")
            return None
        
        if img_bgr is None:
            print(f"图像解码失败，format: {msg.format}")
            return None
        
        # 3. 可选：根据 compressedEncoding 调整色彩空间
        if format_info.get('compressed_encoding') == 'rgb8':
            # 如果是 RGB 编码，需要转为 BGR（OpenCV 默认 BGR）
            img_bgr = cv2.cvtColor(img_bgr, cv2.COLOR_RGB2BGR)
        
        # # 4. 编码为 JPEG 用于存储（统一格式便于 v3.0 视频合并）
        _, jpeg_data = cv2.imencode('.jpg', img_bgr, [cv2.IMWRITE_JPEG_QUALITY, 90])
        
        return jpeg_data.tobytes()
    
    def extract_image1(self, msg, encoding: str = 'rgb8') -> np.ndarray:
        """
        从图像消息中提取 numpy 数组
        
        Args:
            msg: sensor_msgs/Image 消息
            encoding: 图像编码格式
        
        Returns:
            numpy array 图像 (H, W, C)
        """
        # 获取图像尺寸
        height = msg.height
        width = msg.width
        step = msg.step
        
        # 解析图像数据
        if encoding == 'rgb8':
            # RGB 图像
            img_data = np.frombuffer(msg.data, dtype=np.uint8)
            img = img_data.reshape((height, width, 3))
            # RGB 转 BGR (OpenCV 使用 BGR)
            img = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
            return img
        
        elif encoding == 'bgr8':
            # BGR 图像
            img_data = np.frombuffer(msg.data, dtype=np.uint8)
            img = img_data.reshape((height, width, 3))
            return img
        
        elif encoding == 'mono8':
            # 灰度图像
            img_data = np.frombuffer(msg.data, dtype=np.uint8)
            img = img_data.reshape((height, width))
            # 转为三通道
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
            return img
        
        else:
            raise ValueError(f"不支持的图像编码: {encoding}")
    
    def align_timestamps(self, topic_data: Dict[str, List]) -> List[Dict]:
        """
        对齐不同 topic 的时间戳
        
        找到公共时间窗口，按最小时间步长插值
        
        Returns:
            aligned_frames: 对齐后的帧列表，每帧包含各 topic 的对应数据
        """
        print("正在对齐时间戳...")
        
        # 获取所有 topic 的时间戳列表
        timestamps_dict = {}
        for topic, msgs in topic_data.items():
            timestamps_dict[topic] = [m['timestamp'] for m in msgs]
        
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
        
        print(f"对齐后得到 {len(aligned_frames)} 帧")
        return aligned_frames
    
    def create_episodes(self, aligned_frames: List[Dict]) -> List[List[Dict]]:
        episodes = self.config["episodes"]
        
        # 获取动作 topic
        action_topic = self.config.get('action_topic')
        state_topic = self.config.get('state_topic')
        
        for i, frame in enumerate(aligned_frames):
            # 检查是否有有效数据
            has_action = action_topic in frame if action_topic else True
            has_state = state_topic in frame if state_topic else True
            
            if has_action and has_state:
                for item in episodes:
                    if item['starttime'] <= frame['timestamp'] <= item['endtime']:
                        item['frames'].append(frame)

        return episodes
    
    def detect_episodes(self, aligned_frames: List[Dict]) -> List[List[Dict]]:
        """
        检测 episode 边界
        
        根据动作数据的连续性判断 episode
        """
        episodes = []
        current_episode = []
        
        # 获取动作 topic
        action_topic = self.config.get('action_topic')
        
        for i, frame in enumerate(aligned_frames):
            # 检查是否有有效数据
            has_action = action_topic in frame if action_topic else True
            has_state = self.config.get('state_topic') in frame if self.config.get('state_topic') else True
            
            if has_action and has_state:
                current_episode.append(frame)
            else:
                # 无效数据或中断，结束当前 episode
                if len(current_episode) > self.config.get('min_episode_length', 10):
                    episodes.append({'frames': current_episode})
                current_episode = []
        
        # 保存最后一个 episode
        if len(current_episode) > self.config.get('min_episode_length', 10):
            episodes.append({'frames': current_episode})
        
        return episodes
    
    def process_episode(self, episode_frames: List[Dict], episode_idx: int) -> Episode:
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
                state_msg = frame[state_topic]
                state = self.parse_message(state_msg, self.config.get('state_config', {}))
                states.append(state)
            
            # 提取动作
            action_topic = self.config.get('action_topic')
            if action_topic and action_topic in frame:
                action_msg = frame[action_topic]
                action = self.parse_message(action_msg, self.config.get('action_config', {}))
                actions.append(action)
            
            # 提取图像
            for camera in self.config.get('cameras', []):
                camera_topic = camera['topic']
                if camera_topic in frame:
                    img_msg = frame[camera_topic]
                    # img = self.extract_image(img_msg, camera.get('encoding', 'rgb8'))
                    img = self.extract_compressed_image(img_msg)
                    images_dict[camera['name']].append(img)
        
        # 保持数组长度一致（删除不足的部分）
        min_len = min(len(timestamps), len(states), len(actions))
        if min_len < len(timestamps):
            timestamps = timestamps[:min_len]
            states = states[:min_len]
            actions = actions[:min_len]
            for cam_name in images_dict:
                images_dict[cam_name] = images_dict[cam_name][:min_len]
        
        return Episode(
            index=episode_idx,
            timestamps=timestamps,
            states=states,
            actions=actions,
            images=images_dict
        )
    
    # def create_info(
    #     robot_type: str,
    #     fps: int,
    #     state_dim: int,
    #     action_dim: int,
    #     camera_names: List[str] = None
    # ) -> Dict[str, Any]:
    def create_feature(self, episode) -> Dict[str, Any]:
        """
        Args:
            robot_type: 机器人类型标识
            fps: 帧率
            state_dim: 状态向量维度
            action_dim: 动作向量维度
            camera_names: 相机名称列表
            
        Returns:
            符合 LeRobot 规范的 info.json 字典
        """
        state_dim = len(episode.states[0])
        action_dim = len(episode.actions[0])
        camera_names = episode.images.keys()
        
        
        features = {
            "observation.state": {
                "dtype": "float32",
                "shape": [state_dim],
                "info": None
            },
            "action": {
                "dtype": "float32",
                "shape": [action_dim],
                "info": None
            },
            "timestamp": {
                "dtype": "float32",
                "shape": [1],
                "info": None
            },
            "episode_index": {
                "dtype": "int64",
                "shape": [1],
                "info": None
            },
            "index": {
                "dtype": "int64",
                "shape": [1],
                "info": None
            },
            "next.done": {
                "dtype": "bool",
                "shape": [1],
                "info": None
            }
        }
        
        # 添加相机特征
        # video_extensions = {}
        for cam in camera_names:
            feat_name = f"observation.images.{cam}"
            features[feat_name] = {
                "dtype": "image",
                "shape": [480, 640, 3],  # 默认尺寸
                "info": None
            }
            # video_extensions[feat_name] = "mp4"
        
        return features

    def save_dataset(self):
        """保存为 LeRobot 格式"""
        print("正在保存数据集...")
        
        # 保存 meta 信息
        meta_info = {
            "codebase_version": "2.1",
            "robot_type": "aloha",
            "fps": 30,
            "total_episodes": len(self.episodes),
            "total_frames": sum(len(e.timestamps) for e in self.episodes),
            "total_tasks": 1,
            "total_chunks": 1,
            "data_path": "data/chunk-{episode_chunk:03d}/episode_{episode_index:06d}.parquet",
            "video_path": "videos/chunk-{episode_chunk:03d}/{video_key}/episode_{episode_index:06d}.mp4",
        }
        
        episode = self.episodes[0]
        feature = self.create_feature(episode)
        meta_info["feature"] = feature
        with open(self.output_dir / "meta" / "info.json", 'w') as f:
            json.dump(meta_info, f, indent=2)
        
        # 默认一个chunk
        chunk_data_dir = self.output_dir / "data" / f"chunk-{episode.index:03d}"
        chunk_data_dir.mkdir(parents=True, exist_ok=True)
        chunk_video_dir = self.output_dir / "videos" / f"chunk-{episode.index:03d}"
        chunk_video_dir.mkdir(parents=True, exist_ok=True)
        for camera_name in episode.images.keys():
            (chunk_video_dir / f"{camera_name}").mkdir(parents=True, exist_ok=True)

        # 为每个 episode 创建数据文件
        total_episodes = len(self.episodes)
        global_index_counter = 0
        for idx, episode in enumerate(self.episodes):
            is_last = (idx == total_episodes - 1)
            # 保存图像视频
            for camera_name, images in episode.images.items():
                if images:
                    video_path = chunk_video_dir / f"{camera_name}" / f"episode_{episode.index:06d}.mp4"
                    self._save_video(images, str(video_path), fps=self.config.get('sampling_freq', 30))
            
            # 保存状态和动作到 parquet
            num_frames = len(episode.timestamps)
            df_data = {
                'timestamp': episode.timestamps,
                'observation.state': [s.tolist() for s in episode.states],
                'action': [a.tolist() for a in episode.actions],
                'frame_index': np.arange(num_frames),
                'index': np.arange(global_index_counter, global_index_counter + num_frames, dtype=np.int64),
                'episode_index': episode.index,
                'task_index': episode.index
            }
            
            # 添加 next.done 字段（标记 episode 结束）
            # 最后一帧为 True，其他为 False
            done_flags = np.zeros(num_frames, dtype=bool)
            if is_last and num_frames > 0:
                done_flags[-1] = True  # 最后一个 episode 的最后一帧
            df_data['next.done'] = done_flags
            
            # 更新全局索引计数器
            global_index_counter += num_frames
            
            df = pd.DataFrame(df_data)
            df.to_parquet(chunk_data_dir / f"episode_{episode.index:06d}.parquet")
        
        # 保存task
        with open(self.output_dir / "meta" / "tasks.jsonl", 'w', encoding='utf-8') as f:
            for idx, episode in enumerate(self.config["episodes"]):
                f.write(f'{{"task_index": {idx}, "task": "{episode['description']}"}}\n')
            
        print(f"数据集已保存到: {self.output_dir}")
        print(f"  - Episodes: {len(self.episodes)}")
        print(f"  - 总帧数: {meta_info['total_frames']}")
    
    def _save_video(self, images: List[np.ndarray], output_path: str, fps: int = 30):
        """保存图像列表为视频文件"""
        if not images:
            return
        
        img_array = np.frombuffer(images[0], dtype=np.uint8)
        img_bgr = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
        height, width = img_bgr.shape[:2]

        # height, width = images[0].shape[:2]
        fourcc = cv2.VideoWriter_fourcc(*'mp4v')
        video_writer = cv2.VideoWriter(output_path, fourcc, fps, (width, height))
        
        for img in images:
            img_array = np.frombuffer(img, dtype=np.uint8)
            img_bgr = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
            video_writer.write(img_bgr)
        
        video_writer.release()
    
    def convert(self):
        """执行完整的转换流程"""
        # 1. 读取 MCAP 文件
        topic_data = self.read_mcap_file()
        breakpoint()
        topic_data = {k: v for k, v in topic_data.items() if len(v) >= 30}

        aligned_frames = self.align_timestamps(topic_data)
        
        # 3. episodes
        if self.config["episodes"] and len(self.config["episodes"]) > 0:
            episodes = self.create_episodes(aligned_frames)
        else:
            episodes = self.detect_episodes(aligned_frames)
        
        total = len(episodes)
        print(f"共 {total} 个 episodes")  
        
        # 4. 处理每个 episode
        for idx, episode in enumerate(episodes):
            episode_frames = episode['frames']
            print(f"处理 Episode {idx + 1}/{total} ...")
            episode_processed = self.process_episode(episode_frames, idx)
            self.episodes.append(episode_processed)
        
        # 5. 保存数据集
        self.save_dataset()
        
        print("转换完成！")


# ========== 使用示例 ==========

def create_robot_config():
    """
    创建机器人配置示例
    你需要根据实际机器人修改这些配置
    """
    config = {
        'dataset_name': 'my_robot_dataset',
        'robot_type': 'custom_robot',
        'sampling_freq': 30,  # 30 Hz
        'min_episode_length': 10,  # 最少帧数
        
        # Topic 映射
        'state_topic': 'io_teleop/joint_states',
        'action_topic': 'io_teleop/joint_cmd',
        
        # 状态配置 (从 joint_states 中提取关节角度)
        'state_config': {
            'type': 'joint_state',  # ROS 2 消息类型
            'fields': ['position']  # 提取 position 字段
        },
        
        # 动作配置
        'action_config': {
            'type': 'joint_state',
            'fields': ['position']
        },
        
        # 状态维度 (需要根据实际情况设置)
        'state_dim': 7,  # 7 个关节
        'action_dim': 2,  # 2 个动作
        
        # 相机配置
        'cameras': [
            {
                'name': 'ob_camera_01',
                'topic': '/ob_camera_01/color/image_raw/compressed',
                'encoding': 'rgb8',
                'width': 640,
                'height': 480
            },
            {
                'name': 'ob_camera_02',
                'topic': '/ob_camera_02/color/image_raw/compressed',
                'encoding': 'rgb8',
                'width': 640,
                'height': 480
            },
            {
                'name': 'ob_camera_03',
                'topic': '/ob_camera_03/color/image_raw/compressed',
                'encoding': 'rgb8',
                'width': 640,
                'height': 480
            },
            {
                'name': 'ob_camera_04',
                'topic': '/ob_camera_04/color/image_raw/compressed',
                'encoding': 'rgb8',
                'width': 640,
                'height': 480
            }
        ]
    }
    return config

def main():
    # episodes = []
    # with open('data.json', 'r', encoding='utf-8') as f:
    #     loaded_data = json.load(f)
    #     for task in loaded_data["subtasks"]:
    #         description = task["description"]
    #         starttime = task["start_timestamp"]
    #         endtime = task["end_timestamp"]
    #         if starttime and endtime:
    #             starttime = float(starttime)
    #             endtime = float(endtime)
    #             episodes.append({
    #                 "description": description,
    #                 "starttime": starttime,
    #                 "endtime": endtime,
    #                 "frames": []
    #             })

    # 配置
    # mcap_file = "files/mcap_101.mcap"
    mcap_file = "files/mcap_0.mcap"
    output_dir = "lerobot_dataset"
    
    # 创建机器人配置
    config = create_robot_config()
    # config["episodes"] = episodes
    
    # 执行转换
    converter = McapToLeRobot(mcap_file, output_dir, config)
    converter.convert()

from mcap_ros2idl_support import Ros2DecodeFactory
if __name__ == "__main__":
    breakpoint()
    mcap_file = "files/mcap_101.mcap"
    with open(mcap_file, "rb") as f:
        reader = make_reader(f, decoder_factories=[Ros2DecodeFactory()])
        # 使用iter_decoded_messages()获取已解码的消息
        for schema, channel, message, decoded_msg in reader.iter_decoded_messages():
            # decoded_msg 已经是一个Python字典或对象，包含了消息的具体字段
            print(f"Topic: {channel.topic}")
            print(f"Decoded Message: {decoded_msg}")
    # main()