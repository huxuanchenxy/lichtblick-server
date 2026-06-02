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

class LerobotSaver:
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
        (self.output_dir / "data").mkdir(exist_ok=True)
        (self.output_dir / "meta").mkdir(exist_ok=True)
        (self.output_dir / "videos").mkdir(exist_ok=True)

    def save(self):
        """保存为 LeRobot 格式"""
        logging.info("正在保存Lerobot数据集...")
        
        # 保存 meta 信息
        meta_info = {
            "codebase_version": "2.1",
            "robot_type": "aloha",
            "fps": self.config.get('sampling_freq', 30),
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
                    fps = self.config.get('sampling_freq', 30)
                    self._save_video(images, str(video_path), fps)
            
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
            for idx, episode in enumerate(self.config["tasks"]):
                f.write(f'{{"task_index": {idx}, "task": "{episode['description']}"}}\n')
            
        logging.info(f"数据集已保存到: {self.output_dir}")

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
        state_dim = len(episode.states[0]) if len(episode.states) > 0 else 0
        action_dim = len(episode.actions[0]) if len(episode.actions) > 0 else 0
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
