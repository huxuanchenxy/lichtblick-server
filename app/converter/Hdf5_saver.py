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

    def get_state_feature(self):
        feature_config = self.config["feature"]
        features = {}
        for topic_name, info in feature_config.items():
            fields = info["feature"]
            feature_name = self.topic_to_feature(topic_name)
            if info["type"] == TopicType.STATE:
                for field, value in fields.items():
                    feature_name_field = f"{feature_name}/{field}"
                    features[feature_name_field] = value
        return features
    
    def get_camera_names(self):
        feature_config = self.config["feature"]
        names = []
        for topic_name, info in feature_config.items():
            if info["type"] == TopicType.IMAGE:
                camera_name = topic_name.lstrip("/").replace("/", "_")
                names.append(camera_name)
        names.sort()
        return names
    
    def topic_to_feature(self, topic_name):
        feature_config = self.config["feature"]
        info = feature_config[topic_name]
        name = topic_name.lstrip("/").replace("/", "_")
        if info["type"] == TopicType.STATE:
            feature_name = f"observation/{name}"
        elif info["type"] == TopicType.ACTION:   
            feature_name = f"{name}"
        elif info["type"] == TopicType.IMAGE:
            feature_name = f"observation.images.{name}"
        return feature_name
    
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

            # joint_names = self.get_joint_names()
            # hdf5_file.create_dataset("/metadata/joint_names", data=joint_names)
            state_features = self.get_state_feature()
            
            for key, value in state_features.items():
                joint_names = value["names"]
                hdf5_file.create_dataset(f"/metadata/{key}", data=joint_names)


            camera_names = self.get_camera_names()
            hdf5_file.create_dataset("/metadata/camera_names", data=camera_names)
            # timestamps
            timestamps = np.array(episode["timestamps"])
            relative_timestamps = timestamps - timestamps[0]
            hdf5_file.create_dataset("/timestamps", data=relative_timestamps)

            # state
            # df_other_data = []
            for topic_name, data in other_data.items():
                type = self.get_topic_type(topic_name)
                if type != TopicType.STATE:
                    continue
                df_topic = pd.DataFrame(data)
                # feature_name = self.topic_to_feature(topic_name)
                feature_name = topic_name.lstrip("/").replace("/", "_")
                new_col = []
                for col in df_topic.columns:
                    new_col.append(f"{feature_name}.{col}")

                    col_data = np.stack(df_topic[col].values)
                    state_path = f"observations/{feature_name}/{col}"
                    hdf5_file.create_dataset(state_path, data=col_data)
                
                df_topic.columns = new_col

            for topic_name, data in other_data.items():
                type = self.get_topic_type(topic_name)
                if type != TopicType.ACTION:
                    continue
                df_topic = pd.DataFrame(data)
                # 各字段合并一起（position, velocity, effort）
                newcol = df_topic.apply(lambda row: np.concatenate(row.values).tolist(), axis=1)
                # 所有行堆叠一起 成二维数组
                all_data = np.stack(newcol.values)
                # feature_name = self.topic_to_feature(topic_name)
                feature_name = topic_name.lstrip("/").replace("/", "_")
                action_path = f"action/{feature_name}"
                hdf5_file.create_dataset(action_path, data=all_data)
                

            # 保存图像视频
            camera_names1 = []
            for topic_name, images in image_data.items():
                if images:
                    camera_name = topic_name.lstrip("/").replace("/", "_")
                    camera_names1.append(camera_name)
                    video_path = f"/observations/images/{camera_name}"
                    # images_array = np.array([np.frombuffer(img, dtype=np.uint8) for img in images], dtype=object)
                    images_array = np.array([cv2.imdecode(np.frombuffer(img, dtype=np.uint8), cv2.IMREAD_COLOR) for img in images])
                    # dt = h5py.special_dtype(vlen=np.dtype('uint8'))
                    hdf5_file.create_dataset(video_path, data=images_array)
                    # 添加元数据
                    hdf5_file[video_path].attrs['num_frames'] = len(images_array)
                    hdf5_file[video_path].attrs['encoding'] = 'jpeg'
                    hdf5_file[video_path].attrs['quality'] = 90
            
            

    def save(self):
        logging.info("正在保存hdf5数据集...")
        for idx, episode in enumerate(self.episodes):
            self.save_episode(idx, episode)
            
        logging.info(f"数据集已保存到: {self.output_dir}")

    def save1(self):
        logging.info("正在保存hdf5数据集...")
        file_path = self.output_dir / "data.hdf5"
        with h5py.File(file_path , 'w') as hdf5_file:
            for idx, episode in enumerate(self.episodes):
                other_data = episode['data']
                # state
                # df_other_data = []
                for topic_name, data in other_data.items():
                    type = self.get_topic_type(topic_name)
                    if type != TopicType.STATE:
                        continue
                    df_topic = pd.DataFrame(data)
                    feature_name = self.topic_to_feature(topic_name)
                    new_col = []
                    for col in df_topic.columns:
                        new_col.append(f"{feature_name}.{col}")

                        col_data = np.stack(df_topic[col].values)
                        state_path = f"{idx}/{feature_name}/{col}"
                        hdf5_file.create_dataset(state_path, data=col_data)
                    
                    df_topic.columns = new_col

                    # state_path = f"{idx}/{feature_name}"
                    # hdf5_file.create_dataset(state_path, data=df_topic.to_numpy())
                    # df_other_data.append(df_topic)
                

                # # 保存状态
                # state_path = f"{idx}/states"
                # hdf5_file.create_dataset(state_path, data=episode.states)

                # action 合并数据
                df_actions = []
                for topic_name, data in other_data.items():
                    type = self.get_topic_type(topic_name)
                    if type != TopicType.ACTION:
                        continue
                    df_topic = pd.DataFrame(data)
                    newcol = df_topic.apply(lambda row: np.concatenate(row.values).tolist(), axis=1)
                    df_actions.append(newcol)
                
                if len(df_actions) > 0:
                    df_temp = pd.concat(df_actions, axis=1)
                    df_action = pd.DataFrame(
                        df_temp.apply(lambda row: np.concatenate(row.values).tolist(), axis=1),
                        columns=['action']
                    )
                    col_data = np.stack(df_action["action"].values)
                    state_path = f"{idx}/actions"
                    hdf5_file.create_dataset(state_path, data=col_data)
                    # df_other_data.append(df_action)

                # # 保存行为
                # action_path = f"{idx}/actions"
                # hdf5_file.create_dataset(action_path, data=episode.actions)
                # 保存图像视频
                for topic_name, images in episode["images"].items():
                    if images:
                        camera_name = topic_name.lstrip("/").replace("/", "_")
                        video_path = f"{idx}/video/{camera_name}"
                        images_array = np.array([np.frombuffer(img, dtype=np.uint8) for img in images], dtype=object)
                        dt = h5py.special_dtype(vlen=np.dtype('uint8'))
                        hdf5_file.create_dataset(video_path, data=images_array, dtype=dt)
                        # 添加元数据
                        hdf5_file[video_path].attrs['num_frames'] = len(images_array)
                        hdf5_file[video_path].attrs['encoding'] = 'jpeg'
                        hdf5_file[video_path].attrs['quality'] = 90
            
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
