#!/usr/bin/env python3
"""
不使用 LeRobot API，纯文件操作合并 LeRobot 格式数据集
用法: python merge_lerobot_files.py
"""

import os
import json
import shutil
import pandas as pd
from pathlib import Path
from typing import List, Dict, Any
import glob


class LeRobotMerger:
    """纯文件操作的 LeRobot 数据集合并器"""
    
    def __init__(self):
        self.total_episodes = 0
        self.total_frames = 0
        self.episode_offset = 0  # episode 索引偏移量
        
    def merge_datasets(self, dataset_paths: List[str], output_path: str, 
                       task_description: str = None, overwrite: bool = False):
        """
        合并多个 LeRobot 数据集
        
        Args:
            dataset_paths: 要合并的数据集路径列表
            output_path: 输出路径
            task_description: 新任务描述（可选）
            overwrite: 是否覆盖已有输出
        """
        output_dir = Path(output_path)
        
        # 处理输出目录
        if output_dir.exists():
            if overwrite:
                print(f"⚠️  删除已存在的输出目录: {output_dir}")
                shutil.rmtree(output_dir)
            else:
                raise FileExistsError(f"输出目录已存在: {output_dir}")
        
        output_dir.mkdir(parents=True, exist_ok=True)
        
        print("=" * 60)
        print("📦 开始合并 LeRobot 数据集 (纯文件操作)")
        print("=" * 60)
        
        # 1. 验证并收集所有源数据集的元信息
        dataset_infos = []
        for path in dataset_paths:
            path = Path(path)
            if not path.exists():
                raise FileNotFoundError(f"数据集不存在: {path}")
            
            info = self._load_dataset_info(path)
            dataset_infos.append(info)
            print(f"📂 {path.name}: {info['num_episodes']} episodes, {info['num_frames']} frames")
        
        # 2. 创建输出目录结构
        meta_dir = output_dir / "meta"
        data_dir = output_dir / "data"
        videos_dir = output_dir / "videos"
        meta_dir.mkdir(exist_ok=True)
        data_dir.mkdir(exist_ok=True)
        videos_dir.mkdir(exist_ok=True)
        
        # 3. 合并并重新索引所有 episodes
        print("\n🔗 正在合并 episodes...")
        
        # 从第一个数据集读取 info.json 作为模板
        first_info = dataset_infos[0]
        template_info = first_info['info']
        
        # 更新总 episode 数和总帧数
        total_episodes = sum(info['num_episodes'] for info in dataset_infos)
        total_frames = sum(info['num_frames'] for info in dataset_infos)
        
        # 构建新的 info.json
        new_info = {
            "dataset_name": output_dir.name,
            "total_episodes": total_episodes,
            "total_frames": total_frames,
            "fps": template_info.get("fps", 30),
            "robot_type": template_info.get("robot_type", "unknown"),
            "features": template_info.get("features", {}),
        }
        
        # 保存 info.json
        with open(meta_dir / "info.json", 'w') as f:
            json.dump(new_info, f, indent=2)
        
        # 4. 合并 stats.json (合并所有数据集的统计信息)
        print("📊 合并统计信息...")
        merged_stats = self._merge_stats(dataset_infos)
        with open(meta_dir / "stats.json", 'w') as f:
            json.dump(merged_stats, f, indent=2)
        
        # 5. 合并 tasks.jsonl
        print("📝 合并任务信息...")
        self._merge_tasks(dataset_infos, meta_dir, task_description)
        
        # 6. 合并数据帧 (parquet 文件)
        print("📄 合并数据帧...")
        self._merge_frames(dataset_infos, data_dir)
        
        # 7. 复制/合并视频文件
        print("🎬 复制视频文件...")
        self._merge_videos(dataset_infos, videos_dir)
        
        # 8. 保存 episode 索引信息
        print("💾 保存 episode 索引...")
        self._save_episode_index(dataset_infos, meta_dir)
        
        print("\n" + "=" * 60)
        print(f"✅ 合并完成！")
        print(f"📁 输出路径: {output_dir}")
        print(f"📊 总 episodes: {total_episodes}, 总帧数: {total_frames}")
        print("=" * 60)
    
    def _load_dataset_info(self, dataset_path: Path) -> Dict:
        """加载一个数据集的完整信息"""
        meta_dir = dataset_path / "meta"
        data_dir = dataset_path / "data"
        videos_dir = dataset_path / "videos"
        
        # 读取 info.json
        info_path = meta_dir / "info.json"
        if not info_path.exists():
            raise FileNotFoundError(f"找不到 {info_path}")
        
        with open(info_path, 'r') as f:
            info = json.load(f)
        
        # 统计 parquet 文件数量
        parquet_files = list(data_dir.glob("*.parquet"))
        num_frames = 0
        for pf in parquet_files:
            df = pd.read_parquet(pf)
            num_frames += len(df)
        
        # 统计 episodes
        episodes = self._load_episodes_from_parquet(parquet_files)
        num_episodes = len(episodes) if episodes else info.get("total_episodes", 0)
        
        # 检查视频文件
        video_files = list(videos_dir.glob("*.mp4")) if videos_dir.exists() else []
        
        return {
            "path": dataset_path,
            "info": info,
            "num_episodes": num_episodes,
            "num_frames": num_frames,
            "parquet_files": parquet_files,
            "video_files": video_files,
            "episodes": episodes,
        }
    
    def _load_episodes_from_parquet(self, parquet_files: List[Path]) -> List[Dict]:
        """从 parquet 文件中提取 episode 信息"""
        episodes = []
        episode_indices = set()
        
        for pf in parquet_files:
            df = pd.read_parquet(pf)
            if 'episode_index' in df.columns:
                indices = df['episode_index'].unique()
                for idx in indices:
                    if idx not in episode_indices:
                        episode_indices.add(idx)
                        # 获取该 episode 的帧范围
                        ep_df = df[df['episode_index'] == idx]
                        episodes.append({
                            'episode_index': idx,
                            'num_frames': len(ep_df),
                            'file': pf.name,
                        })
        
        return sorted(episodes, key=lambda x: x['episode_index'])
    
    def _merge_stats(self, dataset_infos: List[Dict]) -> Dict:
        """合并所有数据集的统计信息"""
        # 简单合并：取第一个数据集的 stats 作为模板，累加计数
        merged = {
            "total_episodes": sum(info['num_episodes'] for info in dataset_infos),
            "total_frames": sum(info['num_frames'] for info in dataset_infos),
        }
        
        # 如果有 stats.json，可以读取并合并
        for info in dataset_infos:
            stats_path = info['path'] / "meta" / "stats.json"
            if stats_path.exists():
                with open(stats_path, 'r') as f:
                    stats = json.load(f)
                    # 合并统计字段（简单处理：取最大值或累加）
                    for key, value in stats.items():
                        if key not in merged:
                            merged[key] = value
                        elif isinstance(value, (int, float)):
                            if key.startswith('min'):
                                merged[key] = min(merged.get(key, float('inf')), value)
                            elif key.startswith('max'):
                                merged[key] = max(merged.get(key, float('-inf')), value)
                            else:
                                merged[key] = merged.get(key, 0) + value
        
        return merged
    
    def _merge_tasks(self, dataset_infos: List[Dict], meta_dir: Path, 
                     task_description: str = None):
        """合并任务描述文件"""
        all_tasks = []
        task_idx = 0
        
        for info in dataset_infos:
            tasks_path = info['path'] / "meta" / "tasks.jsonl"
            if tasks_path.exists():
                with open(tasks_path, 'r') as f:
                    for line in f:
                        task = json.loads(line.strip())
                        # 更新任务索引
                        task['task_index'] = task_idx
                        if task_description:
                            task['task_description'] = task_description
                        all_tasks.append(task)
                        task_idx += 1
        
        # 如果没有任务文件，创建一个默认任务
        if not all_tasks:
            all_tasks.append({
                "task_index": 0,
                "task_description": task_description or "Merged dataset task",
                "source_datasets": [str(info['path']) for info in dataset_infos],
            })
        
        # 写入合并后的 tasks.jsonl
        with open(meta_dir / "tasks.jsonl", 'w') as f:
            for task in all_tasks:
                f.write(json.dumps(task) + '\n')
    
    def _merge_frames(self, dataset_infos: List[Dict], data_dir: Path):
        """合并所有 parquet 文件，重新索引 episode 和 frame"""
        all_dfs = []
        episode_offset = 0
        frame_offset = 0
        max_episode_in_current = 0
        
        for info in dataset_infos:
            for parquet_file in info['parquet_files']:
                df = pd.read_parquet(parquet_file)
                
                # 找到当前数据集的最大 episode 索引，用于偏移
                if 'episode_index' in df.columns:
                    max_ep = df['episode_index'].max() if len(df) > 0 else 0
                    # 应用偏移
                    df['episode_index'] = df['episode_index'] + episode_offset
                
                # 重新索引 frame_index
                if 'frame_index' in df.columns:
                    df['frame_index'] = df['frame_index'] + frame_offset
                    # 更新 frame_offset
                    frame_offset += len(df)
                
                all_dfs.append(df)
            
            # 更新 episode_offset 为下一个数据集准备
            # 使用第一个文件来获取该数据集的 episode 数量
            if info['parquet_files']:
                first_df = pd.read_parquet(info['parquet_files'][0])
                if 'episode_index' in first_df.columns:
                    max_ep = first_df['episode_index'].max() if len(first_df) > 0 else 0
                    episode_offset += (max_ep + 1)
        
        # 合并所有 DataFrame
        if all_dfs:
            merged_df = pd.concat(all_dfs, ignore_index=True)
            
            # 更新 info.json 中的总帧数
            info_path = data_dir.parent / "meta" / "info.json"
            if info_path.exists():
                with open(info_path, 'r') as f:
                    info = json.load(f)
                info['total_frames'] = len(merged_df)
                with open(info_path, 'w') as f:
                    json.dump(info, f, indent=2)
            
            # 保存合并后的 parquet
            output_file = data_dir / "episodes_merged.parquet"
            merged_df.to_parquet(output_file, index=False)
            print(f"   ✅ 保存数据帧: {len(merged_df)} 行 -> {output_file}")
        else:
            print("   ⚠️  没有数据帧需要合并")
    
    def _merge_videos(self, dataset_infos: List[Dict], videos_dir: Path):
        """复制或合并视频文件"""
        video_counter = 0
        
        for info in dataset_infos:
            for video_file in info['video_files']:
                # 重命名视频文件，避免冲突
                new_name = f"episode_{video_counter:04d}.mp4"
                dest = videos_dir / new_name
                shutil.copy2(video_file, dest)
                video_counter += 1
        
        print(f"   ✅ 复制了 {video_counter} 个视频文件")
    
    def _save_episode_index(self, dataset_infos: List[Dict], meta_dir: Path):
        """保存 episode 索引信息"""
        episode_index = []
        ep_idx = 0
        
        for info in dataset_infos:
            for ep in info['episodes']:
                episode_index.append({
                    'episode_index': ep_idx,
                    'original_episode_index': ep['episode_index'],
                    'source_dataset': str(info['path']),
                    'num_frames': ep['num_frames'],
                    'file': ep['file'],
                })
                ep_idx += 1
        
        with open(meta_dir / "episode_index.json", 'w') as f:
            json.dump(episode_index, f, indent=2)


def main():
    """主函数 - 配置你的数据集路径"""
    
    # ============ 在这里配置你的参数 ============
    
    # 要合并的数据集路径列表
    DATASET_PATHS = [
        "/root/mark/test/d1",
        "/root/mark/test/d2",
        # 可以添加更多
    ]
    
    # 合并后的输出路径
    OUTPUT_PATH = "/root/mark/test/pusht_merged_pure"
    
    # 可选：统一的任务描述
    TASK_DESCRIPTION = "Put the pusht cube to the target"
    
    # 是否覆盖已有输出
    OVERWRITE = True
    
    # =============================================
    
    merger = LeRobotMerger()
    merger.merge_datasets(
        dataset_paths=DATASET_PATHS,
        output_path=OUTPUT_PATH,
        task_description=TASK_DESCRIPTION,
        overwrite=OVERWRITE
    )


if __name__ == "__main__":
    main()