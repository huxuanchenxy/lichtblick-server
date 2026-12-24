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

from app.constants import TopicType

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
            img_float = img.astype(np.float64) / 255.0
            pixels = img_float.reshape(-1, 1)
        else:
            channels = img.shape[2]
            img_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            img_float = img_rgb.astype(np.float64) / 255.0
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

def cal_episode_stats1(df): 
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

def cal_episode_stats(df):
    """
    计算每个特征的统计信息
    
    对于多维特征（如 state, action），每个维度分别计算统计值
    对于标量特征（如 timestamp），计算全局统计值
    """
    stats = {}
    
    for col in df.columns:
        # 检查是否是数组/列表类型
        first_val = df[col].iloc[0]
        is_array = isinstance(first_val, (np.ndarray, list))
        
        if is_array:
            # 多维特征：如 action, state, gripper 等
            # 将所有样本堆叠成 2D 数组 (n_samples, n_dims)
            try:
                values = np.vstack(df[col].values)  # shape: (n_samples, n_dims)
                n_samples, n_dims = values.shape
                
                # 对每个维度分别计算统计值
                stats[col] = {
                    'min': np.min(values, axis=0).tolist(),      # 每个维度的最小值
                    'max': np.max(values, axis=0).tolist(),      # 每个维度的最大值
                    'mean': np.mean(values, axis=0).tolist(),    # 每个维度的均值
                    'std': np.std(values, axis=0).tolist(),      # 每个维度的标准差
                    'count': [n_samples]                            # 样本数（标量）
                }
                
            except Exception as e:
                # 如果堆叠失败，可能是不规则长度，降级处理
                print(f"⚠️ {col} 堆叠失败: {e}")
                stats[col] = {
                    'min': [float(np.min([np.min(v) for v in df[col]]))],
                    'max': [float(np.max([np.max(v) for v in df[col]]))],
                    'mean': [float(np.mean([np.mean(v) for v in df[col]]))],
                    'std': [float(np.std([np.std(v) for v in df[col]]))],
                    'count': [len(df)]
                }
        else:
            # 标量特征：如 timestamp, episode_index 等
            # 整体计算统计值，转为数组
            stats[col] = {
                'min': [float(df[col].min())],
                'max': [float(df[col].max())],
                'mean': [float(df[col].mean())],
                'std': [float(df[col].std())],
                'count': [len(df)]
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

    def get_topic_type(self, topic_name):
        feature_config = self.config["feature"]
        info = feature_config[topic_name]
        return info["type"]

    def topic_to_feature(self, topic_name):
        """产物里的名字 = 配置的 feature，原样使用。

        配置只允许 action / observation.state / observation.images.* 三种前缀，
        所以这里不再补前缀；任何情况都不做猜测。
        """
        feature_config = self.config["feature"]
        info = feature_config[topic_name]
        mapped = str(info.get("feature_name") or "").strip()
        if not mapped:
            # 没走机器人配置的老数据：沿用 topic 名，与改造前一致
            return topic_name.lstrip("/").replace("/", "_")
        return mapped

    def _field_names(self, value, taken):
        """一个字段的维度名：优先用消息里的关节名，重复或缺名时才追加序号。

        taken 是同一 (feature, field) 下已经用掉的名字集合，会原地更新。

        例（关节名唯一）：left_joint1 / left_joint2 ...
        例（两条 topic 都叫 jaw）：jaw.1 / jaw.2
        例（没有关节名，PoseStamped）：x / y / z
        """
        names = [str(n).strip() for n in (value.get("names") or [])]
        dims = value["shape"][0]
        if len(names) != dims or not any(names):
            # 没有名字（PoseStamped 的 x/y/z 等本来就带）或长度对不上：用序号
            names = [str(i) for i in range(dims)]

        result = []
        for name in names:
            unique = name or "dim"
            if unique in taken:
                # 重名：从 1 开始往后找第一个没被占用的
                i = 1
                while f"{unique}.{i}" in taken:
                    i += 1
                unique = f"{unique}.{i}"
            taken.add(unique)
            result.append(unique)
        return result

    def merge_feature(self, feature_config, type):

        all_names = []
        shape = 0
        # 同一 feature 下可能有多个 topic 合并（机械臂 + 夹爪），
        # 每个字段的名字要跨 topic 去重：默认用消息里的关节名，
        # 只有真的重复（或没有名字）时才在后面追加序号。
        used = {}   # (feature, field) -> 已经用掉的名字集合

        for topic_name, info in feature_config.items():
            fields = info["feature"]
            feature_name = self.topic_to_feature(topic_name)
            if info["type"] != type:
                continue
            for field, value in fields.items():
                taken = used.setdefault((feature_name, field), set())
                for name in self._field_names(value, taken):
                    all_names.append(f"{feature_name}.{field}.{name}")
                shape = shape + value["shape"][0]

        if shape > 0:
            return {
                "dtype": "float32",
                "shape": [shape],
                "names": all_names
            }

    def create_feature(self, feature_config) -> Dict[str, Any]:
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
                "dtype": "float64",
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

        for topic_name, info in feature_config.items():
            fields = info["feature"]
            feature_name = self.topic_to_feature(topic_name)
            if info["type"] == TopicType.IMAGE:
                features[feature_name] = fields["image"]
            # elif info["type"] == TopicType.STATE:
            #     for field, value in fields.items():
            #         feature_name_field = f"{feature_name}.{field}"
            #         features[feature_name_field] = value
        
        # 合并states
        feature_state = self.merge_feature(feature_config, TopicType.STATE)
        if feature_state is not None:
            features["observation.state"] = feature_state
        
        # 合并actions
        feature_action = self.merge_feature(feature_config, TopicType.ACTION)
        if feature_action is not None:
            features["action"] = feature_action

        return features
    
    def merge_topic_data(self, data, type):
        df_cols = []
        for topic_name, topic_data in data.items():
            topic_type = self.get_topic_type(topic_name)
            if topic_type != type:
                continue
            df_topic = pd.DataFrame(topic_data)
            # 多列合并为一列
            newcol = df_topic.apply(lambda row: np.concatenate(row.values).tolist(), axis=1)
            df_cols.append(newcol)
        
        if len(df_cols) > 0:
            df_temp = pd.concat(df_cols, axis=1)
            df_data = pd.DataFrame(
                df_temp.apply(lambda row: np.concatenate(row.values).tolist(), axis=1),
                columns=['action']
            )
            return df_data

    def save(self):
        """保存为 LeRobot 格式"""
        logging.info("正在保存Lerobot数据集...")
        feature_config = self.config["feature"]
        
        # 收集feature信息
        feature = self.create_feature(feature_config)
        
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
                

            is_last = (idx == total_episodes - 1)
            # 保存图像视频
            df_images = pd.DataFrame()
            for topic_name, images in episode["images"].items():
                if images:
                    # 视频目录名就是配置的 feature（如 observation.images.ob_camera_01），
                    # 与 info.json 的 key 完全一致
                    video_key = self.topic_to_feature(topic_name)
                    video_path = chunk_video_dir / video_key
                    if not video_path.exists():
                        video_path.mkdir(parents=True, exist_ok=True)

                    video_file = video_path / f"episode_{episode['index']:06d}.mp4"
                    fps = self.config.get('sampling_freq', 30)
                    self._save_video(images, str(video_file), fps)
                    total_videos = total_videos + 1
                    df_image = pd.DataFrame({video_key: images})
                    df_images = pd.concat([df_images, df_image], axis=1)
            
            # 保存状态和动作到 parquet
            num_frames = len(episode['timestamps'])
            timestamps = np.array(episode["timestamps"])
            relative_timestamps = timestamps - timestamps[0]
            df_common = pd.DataFrame({
                'timestamp': relative_timestamps,
                'frame_index': np.arange(num_frames),
                'index': np.arange(global_index_counter, global_index_counter + num_frames, dtype=np.int64),
                'episode_index': episode['index'],
                'task_index': 0
            })
            
            # 其他主题数据
            other_data = episode['data']
            df_other_data = [df_common]

            # state 合并数据
            df_state = self.merge_topic_data(other_data, TopicType.STATE)
            if df_state is not None:
                df_state.columns = ["observation.state"]
                df_other_data.append(df_state)
            
            # action 合并数据
            df_action = self.merge_topic_data(other_data, TopicType.ACTION)
            if df_action is not None:
                df_action.columns = ["action"]
                df_other_data.append(df_action)
            # df_states = []
            # for topic_name, data in other_data.items():
            #     type = self.get_topic_type(topic_name)
            #     if type != TopicType.STATE:
            #         continue
            #     breakpoint()
            #     df_topic = pd.DataFrame(data)
            #     newcol = df_topic.apply(lambda row: np.concatenate(row.values).tolist(), axis=1)
            #     df_states.append(newcol)

            
            # for topic_name, data in other_data.items():
            #     type = self.get_topic_type(topic_name)
            #     if type != TopicType.STATE:
            #         continue
            #     df_topic = pd.DataFrame(data)
            #     feature_name = self.topic_to_feature(topic_name)
            #     new_col = []
            #     for col in df_topic.columns:
            #         new_col.append(f"{feature_name}.{col}")
                   
            #     df_topic.columns = new_col
            #     df_other_data.append(df_topic)
            
            # action 合并数据
            # df_actions = []
            # for topic_name, data in other_data.items():
            #     type = self.get_topic_type(topic_name)
            #     if type != TopicType.ACTION:
            #         continue
            #     df_topic = pd.DataFrame(data)
            #     newcol = df_topic.apply(lambda row: np.concatenate(row.values).tolist(), axis=1)
            #     df_actions.append(newcol)
            
            # if len(df_actions) > 0:
            #     df_temp = pd.concat(df_actions, axis=1)
            #     df_action = pd.DataFrame(
            #         df_temp.apply(lambda row: np.concatenate(row.values).tolist(), axis=1),
            #         columns=['action']
            #     )
            #     df_other_data.append(df_action)

            df = pd.concat(df_other_data, axis=1)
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
                description = episode['description']
                f.write(f'{{"episode_index": {idx}, "description": "{description}", "length": {num_frames}, "task_index": 0 }}\n')

        
        # 保存 meta 信息
        splits = f"0:{total_episodes}"
        meta_info = {
            "codebase_version": "v2.1",
            "robot_type": "aloha",
            "total_episodes": len(self.episodes),
            "total_frames": sum(len(e['timestamps']) for e in self.episodes),
            "total_tasks": total_tasks,
            "total_videos": total_videos,
            "total_chunks": total_chunks,
            "chunks_size": chunks_size,
            "fps": self.config.get('sampling_freq', 30),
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
        # fourcc = cv2.VideoWriter_fourcc(*'avc1')
        video_writer = cv2.VideoWriter(output_path, fourcc, fps, (width, height))
        
        for img in images:
            # img_array = np.frombuffer(img, dtype=np.uint8)
            img_bgr = cv2.imdecode(img, cv2.IMREAD_COLOR)
            video_writer.write(img_bgr)
        
        video_writer.release()    
