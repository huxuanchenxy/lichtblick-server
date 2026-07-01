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

def compute_aggregated_stats_from_df(df):
    images_stats = {}
    for col in df.columns:
        stats = cal_stats_images(df[col])
        if stats is not None:
            images_stats[col] = stats
    return images_stats

def cal_stats_images(images):
    all_pixels = []
    n_channels = None
    total_frames = 0
    
    for idx, jpeg_bytes in enumerate(images):
        # 解码
        img = cv2.imdecode(jpeg_bytes, cv2.IMREAD_COLOR)
        
        if img is None:
            print(f"第 {idx} 帧解码失败，跳过")
            continue
        
        # 检测通道数
        if len(img.shape) == 2:
            channels = 1
            img_float = img.astype(np.float32) / 255.0
            pixels = img_float.reshape(-1, 1)
        else:
            channels = img.shape[2]
            img_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            img_float = img_rgb.astype(np.float32) / 255.0
            pixels = img_float.reshape(-1, channels)
        
        # 检查通道数一致性
        if n_channels is None:
            n_channels = channels
        elif n_channels != channels:
            print(f"警告：第 {idx} 帧通道数不一致 ({n_channels} vs {channels})，跳过")
            continue
        
        all_pixels.append(pixels)
        total_frames += 1
    
    # 合并所有像素
    if not all_pixels:
        return None
    
    all_pixels = np.vstack(all_pixels)
    
    # 计算统计
    if n_channels == 1:
        stats = {
            'min': [[[float(all_pixels.min())]]],
            'max': [[[float(all_pixels.max())]]],
            'mean': [[[float(all_pixels.mean())]]],
            'std': [[[float(all_pixels.std())]]]
        }
    else:
        stats = {
            'min': [[[float(all_pixels[:, c].min())]] for c in range(n_channels)],
            'max': [[[float(all_pixels[:, c].max())]] for c in range(n_channels)],
            'mean': [[[float(all_pixels[:, c].mean())]] for c in range(n_channels)],
            'std': [[[float(all_pixels[:, c].std())]] for c in range(n_channels)],
            'count': [len(all_pixels)]
        }
    stats["count"] = [total_frames]
    # stats['n_channels'] = n_channels
    # stats['n_frames'] = total_frames
    
    return stats

def cal_episode_stats(df): 
    stats = {}
    for col in df.columns:
        if df[col].dtype == 'object' and isinstance(df[col].iloc[0], (np.ndarray, list)):
            # 多维特征（如 action, state）
            values = np.vstack(df[col].values)
            stats[col] = {
                'min': float(np.min(values)),
                'max': float(np.max(values)),
                'mean': float(np.mean(values)),
                'std': float(np.std(values)),
                'count': [len(values)]
            }
            
        else:
            # 标量特征（如 timestamp）
            stats[col] = {
                'min': float(df[col].min()),
                'max': float(df[col].max()),
                'mean': float(df[col].mean()),
                'std': float(df[col].std()),
                'count': [len(df[col])]
            }
    return stats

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
        feature_config = self.config["feature"]
        # camera name mapping
        idx = 0
        camera_names = {}
        for key, value in feature_config.items():
            if "image" in value:
                camera_names[key] = f"camera{idx}"
                idx = idx + 1
        # 收集feature信息
        feature = self.create_feature(feature_config, camera_names)
        
        # 为每个 episode 创建数据文件
        total_episodes = len(self.episodes)
        chunks_size = 1000
        total_chunks = (total_episodes + chunks_size - 1) // chunks_size
        total_videos = 0

        episode_stats = []
        
        global_index_counter = 0
        for idx, episode in enumerate(self.episodes):
            #创建chunk文件夹
            if idx % chunks_size == 0:
                chunk_idx = idx // chunks_size
                chunk_data_dir = self.output_dir / "data" / f"chunk-{chunk_idx:03d}"
                chunk_data_dir.mkdir(parents=True, exist_ok=True)
                chunk_video_dir = self.output_dir / "videos" / f"chunk-{chunk_idx:03d}"
                chunk_video_dir.mkdir(parents=True, exist_ok=True)
                for camera_name in camera_names.values():
                    (chunk_video_dir / f"{camera_name}").mkdir(parents=True, exist_ok=True)

            is_last = (idx == total_episodes - 1)
            # 保存图像视频
            df_images = pd.DataFrame()
            for topic_name, images in episode["images"].items():
                if images:
                    camera_name = camera_names[topic_name]
                    video_path = chunk_video_dir / f"{camera_name}" / f"episode_{episode['index']:06d}.mp4"
                    fps = self.config.get('sampling_freq', 30)
                    self._save_video(images, str(video_path), fps)
                    total_videos = total_videos + 1
                    df_image = pd.DataFrame({
                        f'observation.{camera_name}': images
                    })
                    df_images = pd.concat([df_images, df_image], axis=1)
            
            # 保存状态和动作到 parquet
            num_frames = len(episode['timestamps'])
            
            df_common = pd.DataFrame({
                'timestamp': episode['timestamps'],
                'frame_index': np.arange(num_frames),
                'index': np.arange(global_index_counter, global_index_counter + num_frames, dtype=np.int64),
                'episode_index': episode['index'],
                'task_index': 0
            })

            # 其他主题数据
            other_data = episode['data']
            # 状态
            state_topic = self.config.get('state_topic')
            states = other_data[state_topic]
            df_state = pd.DataFrame(states)
            new_col = []
            for col in df_state.columns:
                if col in ["position", "positions"]:
                    new_col.append(f"observation.state")
                else:
                    new_col.append(f"observation.state.{col}")
                
            df_state.columns = new_col
            
            
            # 行为
            action_topic = self.config.get('action_topic')
            actions = other_data[action_topic]
            df_action = pd.DataFrame(actions)
            new_col = []
            for col in df_action.columns:
                if col in ["position", "positions"]:
                    new_col.append(f"action")
                else:
                    new_col.append(f"action.{col}")
            df_action.columns = new_col
            
            df = pd.concat([df_common, df_state, df_action], axis=1)
            # all_data.append(pd.concat([df_state, df_action], axis=1))
            # df_stats = pd.concat([df_state, df_action], axis=1)
            
            images_stats = compute_aggregated_stats_from_df(df_images)
            other_stats = cal_episode_stats(df)
            images_stats.update(other_stats)
            episode_stats.append({
                "episode_index": episode['index'],
                "stats": images_stats
            })
            
            # 添加 next.done 字段（标记 episode 结束）
            # 最后一帧为 True，其他为 False
            done_flags = np.zeros(num_frames, dtype=bool)
            if is_last and num_frames > 0:
                done_flags[-1] = True  # 最后一个 episode 的最后一帧
            df['next.done'] = done_flags
            
            # 更新全局索引计数器
            global_index_counter += num_frames
            
            df.to_parquet(chunk_data_dir / f"episode_{episode['index']:06d}.parquet")
        
        # df_all = pd.concat(all_data, ignore_index=True)
    
        # stats_list = []
        # for col in df_all.columns:
        #     if df_all[col].dtype == 'object' and isinstance(df_all[col].iloc[0], (np.ndarray, list)):
        #         # 多维特征（如 action, state）
        #         values = np.vstack(df_all[col].values)
        #         stats_list.append({
        #             'feature_name': col,
        #             'mean': float(np.mean(values)),
        #             'std': float(np.std(values)),
        #             'min': float(np.min(values)),
        #             'max': float(np.max(values))
        #         })
        #     else:
        #         # 标量特征（如 timestamp）
        #         stats_list.append({
        #             'feature_name': col,
        #             'mean': float(df_all[col].mean()),
        #             'std': float(df_all[col].std()),
        #             'min': float(df_all[col].min()),
        #             'max': float(df_all[col].max())
        #         })
        
        # # with open('meta/episodes_stats.jsonl', 'w') as f:
        # with open(self.output_dir / "meta" / "episodes_stats.jsonl", 'w', encoding='utf-8') as f:
        #     for stat in stats_list:
        #         f.write(json.dumps(stat) + '\n')
        
        # 保存episode_stats
        with open(self.output_dir / "meta" / "episodes_stats.jsonl", 'w', encoding='utf-8') as f:
            for stat in episode_stats:
                f.write(json.dumps(stat) + '\n')

        # 保存task
        task_info = self.config["task_info"]
        total_tasks = 1
        with open(self.output_dir / "meta" / "tasks.jsonl", 'w', encoding='utf-8') as f:
            # for idx, episode in enumerate(self.config["tasks"]):
            #     f.write(f'{{"task_index": {idx}, "task": "{episode['description']}"}}\n')
            f.write(f'{{"task_index": 0, "task": "{task_info['task']}"}}\n')

        # 保存episodes
        with open(self.output_dir / "meta" / "episodes.jsonl", 'w', encoding='utf-8') as f:
            for idx, episode in enumerate(self.episodes):
                num_frames = len(episode['timestamps'])
                f.write(f'{{"episode_index": {idx}, "length": "{num_frames}", "task_index": 0 }}\n')

        
        # 保存 meta 信息
        splits = f"0:{total_episodes}"
        meta_info = {
            "codebase_version": "v2.1",
            "robot_type": "aloha",
            "fps": self.config.get('sampling_freq', 30),
            "total_episodes": len(self.episodes),
            "total_frames": sum(len(e['timestamps']) for e in self.episodes),
            "total_tasks": total_tasks,
            "total_chunks": total_chunks,
            "chunks_size": chunks_size,
            "total_videos": total_videos,
            "splits": {
                "train": splits
            },
            "data_path": "data/chunk-{episode_chunk:03d}/episode_{episode_index:06d}.parquet",
            "video_path": "videos/chunk-{episode_chunk:03d}/{video_key}/episode_{episode_index:06d}.mp4",
        }
        
        meta_info["features"] = feature
        with open(self.output_dir / "meta" / "info.json", 'w', encoding='utf-8') as f:
            json.dump(meta_info, f, indent=2)

        logging.info(f"数据集已保存到: {self.output_dir}")

    def generate_features_with_dtype(self, data, features):
        names = []
        if hasattr(data, "names"):
            names = data["names"]
        for key, values in data.items():
            if key == "names":
                continue
            feat_name = f"{key}"
            dim = len(values)
            if dim == 0:
                return
            if isinstance(values[0], str):
                dtype = "string"
            else:
                dtype = values.dtype.name
            
            features[feat_name] = {
                "dtype": dtype,
                "shape": [dim],
                "names": names
            }
    
    def create_feature(self, feature_config, camera_names) -> Dict[str, Any]:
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
        
        features = {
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
        
        # state
        state_topic = self.config.get('state_topic')
        if state_topic in feature_config:
            for field, value in feature_config[state_topic].items():
                if field in ["position", "positions"]:
                    feat_name = f"observation.state"
                else:
                    feat_name = f"observation.state.{field}"
                features[feat_name] = value
        
        # action
        state_topic = self.config.get('action_topic')
        if state_topic in feature_config:
            for field, value in feature_config[state_topic].items():
                if field in ["position", "positions"]:
                    feat_name = f"action"
                else:
                    feat_name = f"action.{field}"
                features[feat_name] = value

        # for camera in self.config.get('cameras', []):
        #     name = camera['name']
        #     camera_topic = camera['topic']
        #     if camera_topic in feature_config:
        #         feat_name = f"observation.images.{name}"
        #         features[feat_name] = feature_config[camera_topic]

        for topic_image, name in camera_names.items():
            feat_name = f"observation.images.{name}"
            feature = feature_config[topic_image]["image"]
            features[feat_name] = feature
        
        return features
    
    def create_feature1(self, episode) -> Dict[str, Any]:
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
        
        features = {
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
        
        # state
        if len(episode.states) > 0:
            first = episode.states[0]
            self.generate_features_with_dtype(first, features)
        # action
        if len(episode.actions) > 0:
            first = episode.actions[0]
            self.generate_features_with_dtype(first, features)
        
        # 添加相机特征
        for cam, images in episode.images.items():
            if len(images) == 0:
                continue
            first = images[0]
            img_bgr = cv2.imdecode(first, cv2.IMREAD_COLOR)
            h, w, c = img_bgr.shape
            feat_name = f"observation.images.{cam}"
            features[feat_name] = {
                "dtype": "image",
                "shape": [h, w, c],  # 默认尺寸
                "info": None
            }
            
        return features
    
    def _save_video(self, images: List[np.ndarray], output_path: str, fps):
        """保存图像列表为视频文件"""
        if not images:
            return
        
        # img_array = np.frombuffer(images[0], dtype=np.uint8)
        first = images[0]
        img_bgr = cv2.imdecode(first, cv2.IMREAD_COLOR)
        height, width = img_bgr.shape[:2]
        
        # height, width = images[0].shape[:2]
        fourcc = cv2.VideoWriter_fourcc(*'mp4v')
        video_writer = cv2.VideoWriter(output_path, fourcc, fps, (width, height))
        
        for img in images:
            # img_array = np.frombuffer(img, dtype=np.uint8)
            img_bgr = cv2.imdecode(img, cv2.IMREAD_COLOR)
            video_writer.write(img_bgr)
        
        video_writer.release()    
