#!/usr/bin/env python3
"""
MCAP to LeRobot Dataset Converter
将 MCAP 文件转换为 LeRobot 数据集格式
"""

import os
import json
import numpy as np
import pandas as pd
from pathlib import Path
from typing import Dict, List, Any, Tuple
from datetime import datetime
import cv2
import logging
import shutil
import h5py

from app.constants import TopicType

class Hdf5Saver:
    def __init__(self, 
                 data,
                 output_dir: str,
                 robot_config: Dict[str, Any]):
        self.episodes = data
        self.output_dir = Path(output_dir)
        self.config = robot_config
        # 创建输出目录结构
        if os.path.exists(output_dir):
            shutil.rmtree(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def get_topic_type(self, topic_name):
        feature_config = self.config["feature"]
        info = feature_config[topic_name]
        return info["type"]

    def get_camera_names(self):
        feature_config = self.config["feature"]
        names = []
        for topic_name, info in feature_config.items():
            if info["type"] == TopicType.IMAGE:
                names.append(self._image_name(topic_name))
        names.sort()
        return names

    def _image_name(self, topic_name):
        """相机名：与 LeRobot 一致，用配置的完整 feature（observation.images.ob_camera_01）。"""
        return self._feature_name(topic_name)

    def _feature_name(self, topic_name):
        """产物里的名字 = 配置的 feature，原样使用，规则与 LerobotSaver.topic_to_feature 相同。

        没走机器人配置的老数据（feature_name 为空）沿用 topic 名。
        """
        info = self.config["feature"][topic_name]
        mapped = str(info.get("feature_name") or "").strip()
        if mapped:
            return mapped
        return topic_name.lstrip("/").replace("/", "_")
    
    def _feature_columns(self, df):
        """把一条 topic 的所有字段按列序展平成 (帧数, 维度) 的数组列表，
        每个元素是 (帧数, 某字段维度)。拼接顺序与 _feature_names 一致：
        字段按 df.columns 的顺序，同字段的维度排在一起。"""
        cols = []
        for col in df.columns:
            values = df[col].values
            # 每格是一个数组（如 position 的 6 维）
            arr = np.stack([np.asarray(v, dtype=np.float32).ravel() for v in values])
            cols.append(arr)
        return cols

    def _feature_names(self, topic_name, columns):
        """与 _feature_columns 一一对应的关节名：feature.字段.关节名。"""
        info = self.config["feature"][topic_name]
        feature_name = self._feature_name(topic_name)
        names = []
        for col in columns:
            value = info["feature"].get(col) or {}
            dims = int(np.asarray(value.get("shape") or [0])[0]) or len(value.get("names") or [])
            raw = [str(n) for n in (value.get("names") or [])]
            if len(raw) != dims or not any(raw):
                raw = [str(i) for i in range(dims)]
            names.extend(f"{feature_name}.{col}.{n}" for n in raw)
        return names

    def save_episode(self, idx, episode):
        file_path = self.output_dir / f"episode_{idx}.hdf5"
        other_data = episode['data']
        image_data = episode['images']
        
        with h5py.File(file_path , 'w') as hdf5_file:
            # attr
            root = hdf5_file["/"]
            root.attrs['sim'] = False
            root.attrs['schema_version'] = ""
            root.attrs['fps'] = self.config.get('sampling_freq', 30)
            root.attrs['episode_id'] = idx
            root.attrs['robot_type'] = "aloha"
            task_name = self.config["task_info"]["task"]
            root.attrs['task_name'] = task_name
            
            # metadata
            task_instruction = episode['description']
            dt = h5py.string_dtype(encoding='utf-8')
            hdf5_file.create_dataset("/metadata/task_instruction", data=task_instruction, dtype=dt)

            camera_names = self.get_camera_names()
            hdf5_file.create_dataset("/metadata/camera_names", data=camera_names)
            # timestamps
            timestamps = np.array(episode["timestamps"])
            relative_timestamps = timestamps - timestamps[0]
            hdf5_file.create_dataset("/timestamps", data=relative_timestamps)

            # 按 ALOHA/ACT 数据集规范写入：
            #   observations/qpos            (T, 状态维度)   所有 state 特征按配置顺序合并
            #   action                       (T, 动作维度)   所有 action 特征按配置顺序合并
            #   observations/images/<cam>    (T, H, W, 3)
            # RDT / ACT / LeRobot 的 loader 默认都按这三个 key 读取。
            state_cols, state_names = [], []
            for topic_name, data in other_data.items():
                if self.get_topic_type(topic_name) != TopicType.STATE:
                    continue
                df_topic = pd.DataFrame(data)
                state_cols.extend(self._feature_columns(df_topic))
                state_names.extend(self._feature_names(topic_name, df_topic.columns))

            action_cols, action_names = [], []
            for topic_name, data in other_data.items():
                if self.get_topic_type(topic_name) != TopicType.ACTION:
                    continue
                df_topic = pd.DataFrame(data)
                action_cols.extend(self._feature_columns(df_topic))
                action_names.extend(self._feature_names(topic_name, df_topic.columns))

            if state_cols:
                hdf5_file.create_dataset("observations/qpos",
                                         data=np.concatenate(state_cols, axis=1))
                hdf5_file.create_dataset("/metadata/qpos_names", data=state_names)

            if action_cols:
                hdf5_file.create_dataset("action",
                                         data=np.concatenate(action_cols, axis=1))
                hdf5_file.create_dataset("/metadata/action_names", data=action_names)
                

            # 保存图像：与 ALOHA 真实数据集一致，逐帧存 JPEG 字节串
            #   observations/images/<cam>   (T,)  变长 uint8 字节串
            #   compress_len                (相机数, T) 每帧字节长度，ALOHA 原生字段
            camera_names1 = []
            for topic_name, images in image_data.items():
                if not images:
                    continue
                camera_name = self._image_name(topic_name)
                camera_names1.append(camera_name)
                video_path = f"/observations/images/{camera_name}"
                blobs = [np.frombuffer(img, dtype=np.uint8) for img in images]
                dt = h5py.special_dtype(vlen=np.dtype('uint8'))
                hdf5_file.create_dataset(video_path, data=np.array(blobs, dtype=object), dtype=dt)
                hdf5_file[video_path].attrs['num_frames'] = len(blobs)
                hdf5_file[video_path].attrs['encoding'] = 'jpeg'
                hdf5_file[video_path].attrs['quality'] = 90

            if camera_names1:
                # 长度表按相机名排序，顺序稳定；与 ALOHA 的 compress_len 对应
                compress_len = np.array([
                    [len(b) for b in hdf5_file[f"/observations/images/{cam}"][()]]
                    for cam in sorted(camera_names1)
                ], dtype=np.int64)
                hdf5_file.create_dataset("observations/compress_len", data=compress_len)
            
            

    def save(self):
        logging.info("正在保存hdf5数据集...")
        for idx, episode in enumerate(self.episodes):
            self.save_episode(idx, episode)
            
        logging.info(f"数据集已保存到: {self.output_dir}")

    def _save_video(self, images: List[np.ndarray], output_path: str, fps):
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
