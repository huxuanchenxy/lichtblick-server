import json
import os
from pathlib import Path
from collections import defaultdict

import pandas as pd
import numpy as np
import cv2
from mcap_ros2.reader import read_ros2_messages
from mcap_ros2.writer import Writer as Ros2Writer  # 不需要，只是示意

class MCAPToLeRobotV3:
    def __init__(self, mcap_path, output_dir, dataset_name, fps=30):
        self.mcap_path = mcap_path
        self.output_dir = Path(output_dir)
        self.dataset_name = dataset_name
        self.fps = fps
        
        # 定义topic到feature的映射（需要根据你的数据自定义！）
        self.topic_map = {
            "/joint_states": {
                "feature": "observation.state",
                "extract": self._extract_joint_state
            },
            "/action_cmd": {
                "feature": "action", 
                "extract": self._extract_action
            },
            "/camera/front/image": {
                "feature": "observation.images.front",
                "extract": self._extract_image
            }
        }
        
        # 存储解析结果
        self.episodes_data = defaultdict(list)  # episode_index -> list of frames
        
    def _extract_joint_state(self, msg):
        """提取关节状态：假设7个关节"""
        # 根据实际ROS消息类型调整
        positions = msg.position  # 或 msg.actual.position
        return np.array(positions[:7], dtype=np.float32)
    
    def _extract_action(self, msg):
        """提取动作指令"""
        # 根据实际消息结构提取
        return np.array(msg.position[:7] if hasattr(msg, 'position') else [0]*7, dtype=np.float32)
    
    def _extract_image(self, msg):
        """提取图像并编码为JPEG字节"""
        # 假设是sensor_msgs/Image类型
        # 实际需要处理编码格式（rgb8, bgr8, compressed等）
        import cv2, numpy as np
        # 简化处理：假设是RGB8
        height, width = msg.height, msg.width
        img_array = np.frombuffer(msg.data, dtype=np.uint8).reshape(height, width, -1)
        if msg.encoding == 'rgb8':
            img_bgr = cv2.cvtColor(img_array, cv2.COLOR_RGB2BGR)
        else:
            img_bgr = img_array
        # 编码为JPEG
        _, jpeg = cv2.imencode('.jpg', img_bgr)
        return jpeg.tobytes()
    
    def parse_mcap(self):
        """解析MCAP，按episode组织数据"""
        print(f"解析 MCAP: {self.mcap_path}")
        
        # 使用mcap-ros2-support读取
        from mcap_ros2.decoder import DecoderFactory
        from mcap.mcap0.reader import make_reader
        
        with open(self.mcap_path, 'rb') as f:
            reader = make_reader(f)
            decoder_factory = DecoderFactory()
            
            for schema, channel, message, raw_data in reader.iter_messages():
                # 只处理我们关心的topic
                if channel.topic not in self.topic_map:
                    continue
                    
                # 解码ROS消息
                msg = decoder_factory.decoder_for(
                    schema.encoding, schema.name, schema.data
                ).decode(raw_data)
                
                # 提取时间戳
                timestamp = message.log_time  # 或 publish_time
                
                # 判断episode边界（假设有特定标记或按时间间隔）
                # 这里简化：假设整个MCAP是一个episode
                episode_idx = 0
                
                # 提取feature值
                extract_func = self.topic_map[channel.topic]["extract"]
                feature_name = self.topic_map[channel.topic]["feature"]
                value = extract_func(msg)
                
                # 存储帧数据
                # 需要按照timestamp对齐不同topic的数据
                # 这里简化处理，实际需要按时间同步
                frame = {
                    "timestamp": timestamp,
                    feature_name: value
                }
                self.episodes_data[episode_idx].append(frame)
    
    def build_v3_structure(self):
        """构建v3.0目录结构并写入数据"""
        print("构建 v3.0 目录结构...")
        
        dataset_path = self.output_dir / self.dataset_name
        dataset_path.mkdir(parents=True, exist_ok=True)
        
        # 创建子目录
        (dataset_path / "meta" / "episodes" / "chunk-000").mkdir(parents=True, exist_ok=True)
        (dataset_path / "data" / "chunk-000").mkdir(parents=True, exist_ok=True)
        
        # 收集所有相机名称（从数据中提取）
        camera_keys = set()
        for frames in self.episodes_data.values():
            for frame in frames:
                for key in frame.keys():
                    if key.startswith("observation.images."):
                        camera_keys.add(key)
        
        # 为每个相机创建视频目录
        for cam_key in camera_keys:
            (dataset_path / "videos" / cam_key / "chunk-000").mkdir(parents=True, exist_ok=True)
        
        # 1. 写入data/*.parquet（合并所有episode）
        all_frames = []
        episode_boundaries = []
        
        current_row = 0
        for ep_idx, frames in self.episodes_data.items():
            # 将frames转为DataFrame
            df = pd.DataFrame(frames)
            
            # 添加episode_index和frame_index列
            df['episode_index'] = ep_idx
            df['frame_index'] = range(len(df))
            
            # 记录边界
            episode_boundaries.append({
                "episode_index": ep_idx,
                "length": len(df),
                "data_chunk_index": 0,
                "data_file_index": 0,
                "dataset_from_index": current_row,
                "dataset_to_index": current_row + len(df)
            })
            current_row += len(df)
            
            all_frames.append(df)
        
        # 合并所有episode
        combined_df = pd.concat(all_frames, ignore_index=True)
        
        # 保存data Parquet
        data_path = dataset_path / "data" / "chunk-000" / "file-000.parquet"
        combined_df.to_parquet(data_path, index=False)
        print(f"写入表格数据: {data_path}, {len(combined_df)} 帧")
        
        # 2. 写入video MP4文件
        # 注意：v3要求视频是多个episode合并成一个MP4
        # 这里需要用ffmpeg将每个相机的所有帧编码为单个MP4
        for cam_key in camera_keys:
            video_path = dataset_path / "videos" / cam_key / "chunk-000" / "file-000.mp4"
            # 收集该相机的所有帧（保持时间顺序）
            frames_list = []
            for frames in self.episodes_data.values():
                for frame in frames:
                    if cam_key in frame:
                        frames_list.append(frame[cam_key])
            
            # 用OpenCV写入MP4
            self._write_video(video_path, frames_list, fps=self.fps)
            print(f"写入视频: {video_path}, {len(frames_list)} 帧")
        
        # 3. 写入meta/episodes/*.parquet
        episodes_df = pd.DataFrame(episode_boundaries)
        episodes_path = dataset_path / "meta" / "episodes" / "chunk-000" / "file-000.parquet"
        episodes_df.to_parquet(episodes_path, index=False)
        
        # 4. 写入meta/info.json
        info = {
            "codebase_version": "v3.0",
            "robot_type": "unknown",
            "fps": self.fps,
            "total_episodes": len(self.episodes_data),
            "total_frames": len(combined_df),
            "total_tasks": 0,
            "features": self._build_features_schema(combined_df, camera_keys),
            "data_path": "data/chunk-{chunk_index:03d}/file-{file_index:03d}.parquet",
            "video_path": "videos/{video_key}/chunk-{chunk_index:03d}/file-{file_index:03d}.mp4"
        }
        
        with open(dataset_path / "meta" / "info.json", 'w') as f:
            json.dump(info, f, indent=2)
        
        # 5. 写入tasks.jsonl（如果有任务标注）
        # 如果没有，创建一个空文件或placeholder
        tasks_path = dataset_path / "meta" / "tasks.jsonl"
        with open(tasks_path, 'w') as f:
            f.write('{"task_index": 0, "task": "default"}\n')
        
        # 6. 写入stats.json（可选，训练时需要）
        stats = self._compute_stats(combined_df)
        with open(dataset_path / "meta" / "stats.json", 'w') as f:
            json.dump(stats, f, indent=2)
        
        print(f"\n✅ 转换完成！数据集位于: {dataset_path}")
    
    def _write_video(self, path, frames, fps=30):
        """将JPEG帧序列写入MP4文件"""
        import cv2
        if not frames:
            return
        
        # 解码第一帧获取尺寸
        first_img = cv2.imdecode(np.frombuffer(frames[0], np.uint8), cv2.IMREAD_COLOR)
        h, w = first_img.shape[:2]
        
        fourcc = cv2.VideoWriter_fourcc(*'mp4v')
        out = cv2.VideoWriter(str(path), fourcc, fps, (w, h))
        
        for jpeg_data in frames:
            img = cv2.imdecode(np.frombuffer(jpeg_data, np.uint8), cv2.IMREAD_COLOR)
            out.write(img)
        
        out.release()
    
    def _build_features_schema(self, df, camera_keys):
        """构建features schema"""
        features = {}
        
        # 添加numeric特征
        for col in ['observation.state', 'action']:
            if col in df.columns:
                # 猜测维度：取第一行的长度
                sample = df[col].iloc[0]
                if isinstance(sample, np.ndarray):
                    shape = [sample.shape[0]]
                else:
                    shape = [1]
                features[col] = {
                    "dtype": "float32",
                    "shape": shape
                }
        
        # 添加视频特征
        for cam_key in camera_keys:
            features[cam_key] = {
                "dtype": "video",
                "shape": [720, 720, 4],  # 需要根据实际尺寸调整
                "info": {
                    "video.fps": self.fps
                }
            }
        
        # 添加元数据列
        for col in ['episode_index', 'frame_index', 'timestamp']:
            if col in df.columns:
                features[col] = {"dtype": "int64"} if col != 'timestamp' else {"dtype": "float32"}
        
        return features
    
    def _compute_stats(self, df):
        """计算统计信息"""
        stats = {}
        for col in ['observation.state', 'action']:
            if col in df.columns:
                # 将list列转为矩阵
                arr = np.stack(df[col].values)
                stats[col] = {
                    "mean": arr.mean(axis=0).tolist(),
                    "std": arr.std(axis=0).tolist(),
                    "min": arr.min(axis=0).tolist(),
                    "max": arr.max(axis=0).tolist()
                }
        return stats
    
    def run(self):
        """执行完整转换流程"""
        self.parse_mcap()
        self.build_v3_structure()

# 使用示例
if __name__ == "__main__":
    converter = MCAPToLeRobotV3(
        mcap_path="path/to/your/data.mcap",
        output_dir="./converted_datasets",
        dataset_name="my_dataset",
        fps=30
    )
    converter.run()