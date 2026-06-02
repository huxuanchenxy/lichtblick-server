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
        

    def save(self):
        logging.info("正在保存hdf5数据集...")
        file_path = self.output_dir / "data.hdf5"
        with h5py.File(file_path , 'w') as hdf5_file:
            for idx, episode in enumerate(self.episodes):
                # 保存状态
                state_path = f"{idx}/states"
                hdf5_file.create_dataset(state_path, data=episode.states)

                # 保存行为
                action_path = f"{idx}/actions"
                hdf5_file.create_dataset(action_path, data=episode.actions)

                # 保存图像视频
                for camera_name, images in episode.images.items():
                    if images:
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
