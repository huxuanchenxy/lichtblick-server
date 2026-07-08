import numpy as np
import pandas as pd
from datetime import datetime
from typing import Dict, List, Any, Tuple
import logging

class TimeAligner:
    """基于LeRobot标准的时间对齐器"""
    
    def __init__(self, sampling_freq: float = 30.0, tolerance_ratio: float = 1.5):
        """
        Args:
            sampling_freq: 目标采样频率 (Hz)
            tolerance_ratio: 时间容差倍数，用于向前查找时的最大间隔检查
        """
        self.sampling_freq = sampling_freq
        self.time_step = 1.0 / sampling_freq
        self.tolerance_ratio = tolerance_ratio
        self.max_time_gap = self.time_step * tolerance_ratio
        
    def align_topics(self, topic_data: Dict[str, List[Dict]]) -> List[Dict]:
        """
        将多个topic的数据对齐到统一时间轴
        
        Args:
            topic_data: {topic_name: [{'timestamp': float, 'data': any}, ...]}
            
        Returns:
            aligned_frames: [{'timestamp': float, topic1: data1, topic2: data2, ...}, ...]
        """
        # 1. 提取每个topic的时间戳
        timestamps_dict = {}
        for topic, msgs in topic_data.items():
            timestamps_dict[topic] = np.array([m['timestamp'] for m in msgs])
        
        # 2. 打印每个topic的时间范围
        self._print_time_ranges(topic_data, timestamps_dict)
        
        # 3. 确定公共时间范围（使用所有topic的完整范围）
        all_min_times = [ts[0] for ts in timestamps_dict.values() if len(ts) > 0]
        all_max_times = [ts[-1] for ts in timestamps_dict.values() if len(ts) > 0]
        
        if not all_min_times or not all_max_times:
            logging.error("没有有效的时间戳数据")
            return []
        
        # 使用所有topic的最小值和最大值作为公共范围
        # 这样会覆盖所有数据，缺失的部分用向前填充处理
        global_min_time = min(all_min_times)
        global_max_time = max(all_max_times)
        
        logging.info(f"全局时间范围: {datetime.fromtimestamp(global_min_time)} -> {datetime.fromtimestamp(global_max_time)}")
        
        # 4. 生成统一的目标时间轴（均匀间隔）
        target_timestamps = np.arange(global_min_time, global_max_time, self.time_step)
        
        # 如果最后一个时间点没有刚好落在边界，确保包含end_time
        if target_timestamps[-1] < global_max_time:
            target_timestamps = np.append(target_timestamps, global_max_time)
        
        logging.info(f"生成目标时间轴: {len(target_timestamps)} 个时间点, 步长={self.time_step:.4f}s")
        
        # 5. 为每个topic创建pandas Series以便使用asof查询
        topic_series = {}
        for topic, msgs in topic_data.items():
            if not msgs:
                continue
            
            # 构建时间序列
            timestamps = [m['timestamp'] for m in msgs]
            data_list = [m['data'] for m in msgs]
            
            # 创建Series并按时间索引排序
            series = pd.Series(data_list, index=timestamps)
            series = series.sort_index()
            topic_series[topic] = series
            
            # 检查时间间隔是否过大
            time_diffs = np.diff(timestamps)
            if len(time_diffs) > 0:
                max_gap = np.max(time_diffs)
                if max_gap > self.max_time_gap:
                    logging.warning(f"Topic {topic} 的最大时间间隔 {max_gap:.3f}s 超过容差 {self.max_time_gap:.3f}s")
        
        # 6. 执行"Latest-At"对齐
        aligned_frames = []
        missing_data_stats = {topic: 0 for topic in topic_series.keys()}
        
        for target_ts in target_timestamps:
            frame = {'timestamp': target_ts}
            frame_time = datetime.fromtimestamp(target_ts)
            
            for topic, series in topic_series.items():
                # 使用asof查找最新的数据（时间 <= target_ts）
                latest_value = series.asof(target_ts)
                
                # 检查是否找到数据
                if pd.isna(latest_value):
                    missing_data_stats[topic] += 1
                    # 如果没有历史数据，尝试使用第一个可用的数据（未来数据）
                    if len(series) > 0:
                        # 向后查找（未来数据）
                        future_idx = series.index[series.index >= target_ts]
                        if len(future_idx) > 0:
                            latest_value = series[future_idx[0]]
                            logging.debug(f"Topic {topic} at {frame_time}: 使用未来数据")
                        else:
                            # 完全没有数据
                            logging.warning(f"Topic {topic} at {frame_time}: 完全没有数据")
                            continue
                
                # 可选：检查时间差是否过大
                if hasattr(latest_value, '__len__') and len(latest_value) > 0:
                    # 获取实际使用的时间戳（如果series.asof返回的是Series，需要提取索引）
                    if isinstance(latest_value, pd.Series):
                        actual_ts = latest_value.index[0]
                        latest_value = latest_value.iloc[0]
                    else:
                        # 对于标量值，我们需要找到对应的时间戳
                        # 这种方法效率较低，但更清晰
                        idx = series[series == latest_value].index
                        actual_ts = idx[0] if len(idx) > 0 else target_ts
                    
                    time_diff = abs(target_ts - actual_ts)
                    if time_diff > self.max_time_gap:
                        logging.debug(f"Topic {topic} at {frame_time}: 时间差 {time_diff:.3f}s 超过容差 {self.max_time_gap:.3f}s")
                
                frame[topic] = latest_value
            
            aligned_frames.append(frame)
        
        # 7. 统计和数据质量报告
        total_frames = len(aligned_frames)
        logging.info(f"对齐完成: 总帧数={total_frames}")
        
        for topic, missing_count in missing_data_stats.items():
            missing_rate = missing_count / total_frames * 100
            logging.info(f"  Topic {topic}: 缺失 {missing_count}/{total_frames} ({missing_rate:.1f}%)")
        
        return aligned_frames
    
    def _print_time_ranges(self, topic_data: Dict, timestamps_dict: Dict):
        """打印每个topic的时间范围"""
        for topic, msgs in topic_data.items():
            if msgs:
                start = datetime.fromtimestamp(msgs[0]['timestamp'])
                end = datetime.fromtimestamp(msgs[-1]['timestamp'])
                duration = msgs[-1]['timestamp'] - msgs[0]['timestamp']
                logging.info(f"Topic: {topic}")
                logging.info(f"  时间范围: {start} -> {end}")
                logging.info(f"  持续时间: {duration:.3f}s")
                logging.info(f"  数据点数: {len(msgs)}")
                if len(msgs) > 1:
                    avg_interval = duration / (len(msgs) - 1)
                    logging.info(f"  平均间隔: {avg_interval:.3f}s ({1/avg_interval:.1f} Hz)")