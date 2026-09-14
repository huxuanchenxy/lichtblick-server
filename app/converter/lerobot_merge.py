#!/usr/bin/env python3

import os
import json
import shutil
import re
import pandas as pd
import logging
import uuid
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any, Optional, Set
from collections import defaultdict
from app.utils.download_minio import download_lerobot, upload_file

from app.repos import OtherRepo
from app.utils.memory_log import MemoryLog

repoOther = OtherRepo()
# logger = logging.getLogger(__name__)

class LeRobotMergerV21:
    """LeRobot v2.1 格式数据集合并器"""
    
    EPISODES_PER_CHUNK = 1000
    
    def __init__(self, log):
        self.log = log
        self.frame_offset = 0
        self.total_episodes = 0
        self.total_frames = 0
        self.new_episode_index = 0
        
        # 任务去重映射: task描述 -> 新task_index
        self.task_desc_to_new_index = {}
        # 任务索引映射: (源数据集路径, 旧task_index) -> 新task_index
        self.task_index_mapping = {}
        self.next_task_index = 0
        
        # episode_index 映射: (源数据集路径, 旧episode_index) -> 新episode_index
        self.episode_index_mapping = {}
        
    def merge_datasets(self, dataset_paths: List[str], output_path: str, overwrite: bool = False):
        """
        合并多个 v2.1 格式的 LeRobot 数据集
        """
        output_dir = Path(output_path)
        
        if output_dir.exists():
            if overwrite:
                self.log.info(f"⚠️  删除已存在的输出目录: {output_dir}")
                shutil.rmtree(output_dir)
            else:
                raise FileExistsError(f"输出目录已存在: {output_dir}")
        
        output_dir.mkdir(parents=True, exist_ok=True)
        
        self.log.info("=" * 70)
        self.log.info("📦 合并 LeRobot v2.1 格式数据集")
        self.log.info("=" * 70)
        
        # 1. 加载所有数据集信息
        dataset_infos = []
        for path in dataset_paths:
            path = Path(path)
            if not path.exists():
                raise FileNotFoundError(f"数据集不存在: {path}")
            
            info = self._load_dataset_info(path)
            dataset_infos.append(info)
            self.log.info(f"📂 {path.name}: {info['num_episodes']} episodes, {info['num_frames']} frames")
        
        self.log.info("\n🔍 验证 features 一致性...")
        self._validate_features(dataset_infos)

        # 2. 创建输出目录结构
        meta_dir = output_dir / "meta"
        data_dir = output_dir / "data"
        videos_dir = output_dir / "videos"
        meta_dir.mkdir(parents=True, exist_ok=True)
        data_dir.mkdir(parents=True, exist_ok=True)
        videos_dir.mkdir(parents=True, exist_ok=True)
        
        # 3. 第一遍：收集所有任务，按描述去重，建立 task_index 映射
        all_tasks = []
        
        for info in dataset_infos:
            tasks = self._load_tasks(info['path'])
            for task in tasks:
                old_task_idx = task['task_index']
                # 获取任务描述，兼容 task 和 task_description 字段
                task_desc = task.get('task', task.get('task_description', ''))
                
                # 检查是否已存在相同描述的任务
                if task_desc in self.task_desc_to_new_index:
                    new_task_idx = self.task_desc_to_new_index[task_desc]
                    self.log.info(f"      {info['path'].name} task_{old_task_idx} -> task_{new_task_idx} (已存在相同描述)")
                else:
                    new_task_idx = self.next_task_index
                    self.next_task_index += 1
                    self.task_desc_to_new_index[task_desc] = new_task_idx
                    
                    # 保存新任务（使用原始字段名）
                    new_task = task.copy()
                    new_task['task_index'] = new_task_idx
                    all_tasks.append(new_task)
                    self.log.info(f"      {info['path'].name} task_{old_task_idx} -> task_{new_task_idx} (新任务: '{task_desc[:40]}...')")
                
                # 记录映射: (源路径, 旧task_index) -> 新task_index
                mapping_key = (str(info['path']), old_task_idx)
                self.task_index_mapping[mapping_key] = new_task_idx
        
        # 打印汇总信息
        self.log.info(f"\n   ✅ 共 {len(all_tasks)} 个唯一任务 (去重后)")
        self.log.info(f"   ✅ 总共处理了 {len(self.task_index_mapping)} 个任务映射")
        
        # 4. 第二遍：复制数据并更新索引
        self.log.info("\n🔗 正在合并 episodes...")
        all_video_keys = set()
        for info in dataset_infos:
            all_video_keys.update(info['video_keys'])
        
        # 存储 episode 元数据（包含 task_index）
        episode_meta_list = []
        
        for info in dataset_infos:
            self.log.info(f"\n   处理: {info['path'].name}")
            
            episode_meta = self._copy_and_reindex_data(
                info, data_dir, videos_dir, all_video_keys
            )
            episode_meta_list.extend(episode_meta)
        
        self.total_episodes = len(episode_meta_list)
        self.log.info(f"\n   ✅ 总共合并了 {self.total_episodes} 个 episodes")
        self.log.info(f"   ✅ 总共 {self.frame_offset} 帧")
        
        # 5. 处理 episodes_stats.jsonl（更新 episode_index）
        self.log.info("\n📊 处理 episode stats...")
        all_episode_stats = []
        for info in dataset_infos:
            stats = self._load_episode_stats(info['path'])
            for stat in stats:
                old_ep_idx = stat.get('episode_index')
                if old_ep_idx is not None:
                    mapping_key = (str(info['path']), old_ep_idx)
                    if mapping_key in self.episode_index_mapping:
                        stat['episode_index'] = self.episode_index_mapping[mapping_key]
                        all_episode_stats.append(stat)
                    else:
                        self.log.info(f"   ⚠️  警告: 找不到 episode 映射: {info['path'].name} ep_{old_ep_idx}")
        
        self.log.info(f"   ✅ 共 {len(all_episode_stats)} 条 stats")
        
        # 6. 保存元数据
        self.log.info("\n💾 保存元数据...")
        
        chunks_size = self.EPISODES_PER_CHUNK
        self.total_tasks = len(all_tasks)
        self.total_chunks = (self.total_episodes + chunks_size - 1) // chunks_size
        self._save_info(meta_dir, dataset_infos)
        self._save_episodes_jsonl(meta_dir, episode_meta_list)
        self._save_tasks_jsonl(meta_dir, all_tasks)
        self._save_episode_stats(meta_dir, all_episode_stats)
        
        self.log.info("\n" + "=" * 70)
        self.log.info(f"✅ 合并完成！")
        self.log.info(f"📁 输出路径: {output_dir}")
        self.log.info(f"📊 总 episodes: {self.total_episodes}")
        self.log.info(f"📊 总帧数: {self.frame_offset}")
        self.log.info(f"📋 总任务数: {len(all_tasks)} (去重后)")
        self.log.info(f"📹 视频 keys: {list(all_video_keys)}")
        self.log.info("=" * 70)
    
    def _validate_features(self, dataset_infos: List[Dict]):
        """
        验证所有数据集的 features 是否一致
        如果不一致，打印详细差异并抛出异常，拒绝合并
        """
        if len(dataset_infos) <= 1:
            self.log.info("   ✅ 只有一个数据集，无需验证")
            return
        
        # 提取所有 features
        all_features = []
        for info in dataset_infos:
            features = info['info'].get('features', {})
            all_features.append({
                'path': info['path'],
                'name': info['path'].name,
                'features': features,
                'feature_names': set(features.keys()),
            })
        
        # 取第一个数据集的 features 作为基准
        base = all_features[0]
        base_names = base['feature_names']
        base_features = base['features']
        
        has_error = False
        error_messages = []
        
        self.log.info(f"   📋 基准数据集: {base['name']}")
        self.log.info(f"   📋 基准特征: {sorted(base_names)}")
        
        for f in all_features[1:]:
            self.log.info(f"\n   🔍 检查: {f['name']}")
            
            # 检查 1: 特征名称是否完全一致
            if f['feature_names'] != base_names:
                has_error = True
                missing = base_names - f['feature_names']
                extra = f['feature_names'] - base_names
                if missing:
                    error_messages.append(f"   ❌ {f['name']} 缺少特征: {sorted(missing)}")
                if extra:
                    error_messages.append(f"   ❌ {f['name']} 多出特征: {sorted(extra)}")
                continue  # 名称都不一致，没必要继续检查 dtype 和 shape
            
            # 检查 2: 每个特征的 dtype 和 shape 是否一致
            for key in base_names:
                base_feat = base_features[key]
                curr_feat = f['features'][key]
                
                # 检查 dtype
                base_dtype = base_feat.get('dtype')
                curr_dtype = curr_feat.get('dtype')
                if base_dtype != curr_dtype:
                    has_error = True
                    error_messages.append(
                        f"   ❌ {f['name']} 特征 '{key}' dtype 不一致: "
                        f"基准={base_dtype}, 实际={curr_dtype}"
                    )
                
                # 检查 shape
                base_shape = base_feat.get('shape')
                curr_shape = curr_feat.get('shape')
                if base_shape != curr_shape:
                    has_error = True
                    error_messages.append(
                        f"   ❌ {f['name']} 特征 '{key}' shape 不一致: "
                        f"基准={base_shape}, 实际={curr_shape}"
                    )
        
        # 如果有错误，打印汇总并拒绝合并
        if has_error:
            self.log.info("\n" + "=" * 70)
            self.log.info("❌ 合并被拒绝: features 不一致！")
            self.log.info("=" * 70)
            self.log.info("\n".join(error_messages))
            self.log.info("=" * 70)
            raise ValueError(
                f"features 不一致，拒绝合并！\n"
                f"基准数据集: {base['name']}\n"
                f"问题详情: {error_messages[0] if error_messages else '请检查上方日志'}"
            )
        
        self.log.info(f"\n   ✅ 所有数据集的 features 完全一致！")
        self.log.info(f"   📋 特征列表: {sorted(base_names)}")

    def _load_dataset_info(self, dataset_path: Path) -> Dict:
        """加载 v2.1 数据集的完整信息"""
        meta_dir = dataset_path / "meta"
        data_dir = dataset_path / "data"
        videos_dir = dataset_path / "videos"
        
        info_path = meta_dir / "info.json"
        if not info_path.exists():
            raise FileNotFoundError(f"找不到 {info_path}")
        
        with open(info_path, 'r') as f:
            info = json.load(f)
        
        episodes = []
        num_frames = 0
        
        if data_dir.exists():
            for chunk_dir in sorted(data_dir.glob("chunk-*")):
                if chunk_dir.is_dir():
                    for parquet_file in sorted(chunk_dir.glob("episode_*.parquet")):
                        match = re.search(r'episode_(\d+)\.parquet', parquet_file.name)
                        if match:
                            ep_idx = int(match.group(1))
                            episodes.append(ep_idx)
                            df = pd.read_parquet(parquet_file)
                            num_frames += len(df)
        
        video_keys = set()
        if videos_dir.exists():
            for chunk_dir in videos_dir.glob("chunk-*"):
                if chunk_dir.is_dir():
                    for key_dir in chunk_dir.iterdir():
                        if key_dir.is_dir():
                            video_keys.add(key_dir.name)
        
        return {
            "path": dataset_path,
            "info": info,
            "num_episodes": len(episodes),
            "num_frames": num_frames,
            "episode_indices": sorted(episodes),
            "video_keys": video_keys,
        }
    
    def _copy_and_reindex_data(self, info: Dict, data_dir: Path, 
                                videos_dir: Path, all_video_keys: Set[str]) -> List[Dict]:
        """复制并重新编号数据和视频文件，更新 task_index"""
        src_path = info['path']
        src_data_dir = src_path / "data"
        src_videos_dir = src_path / "videos"
        
        episode_meta = []
        self.total_videos = 0
        
        if src_data_dir.exists():
            for chunk_dir in sorted(src_data_dir.glob("chunk-*")):
                if not chunk_dir.is_dir():
                    continue
                
                for parquet_file in sorted(chunk_dir.glob("episode_*.parquet")):
                    df = pd.read_parquet(parquet_file)
                    
                    original_ep_idx = df['episode_index'].iloc[0] if len(df) > 0 else 0
                    
                    # 获取旧的 task_index
                    old_task_idx = None
                    if 'task_index' in df.columns:
                        old_task_idx = df['task_index'].iloc[0] if len(df) > 0 else None
                    
                    # 映射新的 task_index
                    new_task_idx = 0
                    if old_task_idx is not None:
                        mapping_key = (str(src_path), old_task_idx)
                        if mapping_key in self.task_index_mapping:
                            new_task_idx = self.task_index_mapping[mapping_key]
                        else:
                            self.log.info(f"   ⚠️  警告: 找不到 task_index 映射: {src_path} task_{old_task_idx}")
                    
                    # 计算新的 episode_index
                    new_ep_idx = self.new_episode_index
                    self.new_episode_index += 1
                    
                    # 记录 episode 映射（用于更新 stats）
                    ep_mapping_key = (str(src_path), original_ep_idx)
                    self.episode_index_mapping[ep_mapping_key] = new_ep_idx

                    chunk_idx = new_ep_idx // self.EPISODES_PER_CHUNK
                    chunk_dir_name = f"chunk-{chunk_idx:03d}"
                    
                    # ---- 复制数据文件 ----
                    target_chunk_dir = data_dir / chunk_dir_name
                    target_chunk_dir.mkdir(parents=True, exist_ok=True)
                    
                    # ✅ 更新所有索引
                    df['episode_index'] = new_ep_idx
                    if 'task_index' in df.columns:
                        df['task_index'] = new_task_idx
                    if 'frame_index' in df.columns:
                        df['frame_index'] = df['frame_index'] + self.frame_offset
                    
                    target_file = target_chunk_dir / f"episode_{new_ep_idx:06d}.parquet"
                    df.to_parquet(target_file, index=False)
                    self.frame_offset += len(df)
                    
                    # ---- 复制视频文件 ----
                    if src_videos_dir.exists():
                        for key in all_video_keys:
                            src_chunk_idx = original_ep_idx // self.EPISODES_PER_CHUNK
                            src_chunk_name = f"chunk-{src_chunk_idx:03d}"
                            
                            src_video_dir = src_videos_dir / src_chunk_name / key
                            if src_video_dir.exists():
                                src_video = src_video_dir / f"episode_{original_ep_idx:06d}.mp4"
                                if src_video.exists():
                                    target_video_dir = videos_dir / chunk_dir_name / key
                                    target_video_dir.mkdir(parents=True, exist_ok=True)
                                    target_video = target_video_dir / f"episode_{new_ep_idx:06d}.mp4"
                                    shutil.copy2(src_video, target_video)
                                    self.total_videos += 1
                    
                    # 🔧 获取 description
                    description = ""
                    episodes = self._load_episodes(src_path)
                    for info in episodes:
                        if info.get('episode_index') == original_ep_idx:
                            description = info.get('description')
                            break

                    # episodes.jsonl 包含 episode_index, num_frames, task_index
                    episode_meta.append({
                        'episode_index': new_ep_idx,
                        'num_frames': len(df),
                        'task_index': new_task_idx,
                        'description': description
                    })
        
        return episode_meta
    
    def _load_tasks(self, dataset_path: Path) -> List[Dict]:
        """加载 tasks.jsonl"""
        tasks_path = dataset_path / "meta" / "tasks.jsonl"
        tasks = []
        if tasks_path.exists():
            with open(tasks_path, 'r', encoding='utf-8') as f:
                for line in f:
                    if line.strip():
                        tasks.append(json.loads(line.strip()))
        return tasks
    
    def _load_episode_stats(self, dataset_path: Path) -> List[Dict]:
        """加载 episodes_stats.jsonl"""
        stats_path = dataset_path / "meta" / "episodes_stats.jsonl"
        stats = []
        if stats_path.exists():
            with open(stats_path, 'r', encoding='utf-8') as f:
                for line in f:
                    if line.strip():
                        stats.append(json.loads(line.strip()))
        return stats
    
    def _load_episodes(self, dataset_path: Path) -> List[Dict]:
        """加载 episodes.jsonl"""
        episodes_path = dataset_path / "meta" / "episodes.jsonl"
        episodes = []
        if episodes_path.exists():
            with open(episodes_path, 'r', encoding='utf-8') as f:
                for line in f:
                    if line.strip():
                        episodes.append(json.loads(line.strip()))
        return episodes
    
    def _save_info(self, meta_dir: Path, dataset_infos: List[Dict]):
        """保存 info.json，使用 v2.1 标准格式"""
        template_info = dataset_infos[0]['info']
        
        # ✅ v2.1 标准写法：单个字符串模板，使用 {video_key} 占位符
        video_path_template = "videos/chunk-{episode_chunk:03d}/{video_key}/episode_{episode_index:06d}.mp4"
        
        splits = f"0:{self.total_episodes}"
        new_info = {
            "codebase_version": "v2.1",
            "robot_type": template_info.get("robot_type", "unknown"),
            "total_episodes": self.total_episodes,
            "total_frames": self.frame_offset,
            "total_tasks": self.total_tasks,
            "total_videos": self.total_videos,
            "total_chunks": self.total_chunks,
            "chunks_size": self.EPISODES_PER_CHUNK,
            "fps": template_info.get("fps", 30),
            "splits": {
                "train": splits
            },
            "data_path": "data/chunk-{episode_chunk:03d}/episode_{episode_index:06d}.parquet",
            "video_path": video_path_template, 
            "features": template_info.get("features", {}),
        }
        
        with open(meta_dir / "info.json", 'w', encoding='utf-8') as f:
            json.dump(new_info, f, indent=2, ensure_ascii=False)
    
    def _save_episodes_jsonl(self, meta_dir: Path, episode_meta: List[Dict]):
        """保存 episodes.jsonl，包含 task_index"""
        with open(meta_dir / "episodes.jsonl", 'w', encoding='utf-8') as f:
            for meta in episode_meta:
                entry = {
                    "episode_index": meta['episode_index'],
                    "num_frames": meta['num_frames'],
                    "task_index": meta['task_index'],
                    "description": meta['description']
                }
                f.write(json.dumps(entry, ensure_ascii=False) + '\n')
    
    def _save_tasks_jsonl(self, meta_dir: Path, tasks: List[Dict]):
        """保存 tasks.jsonl，使用标准 task 字段"""
        if not tasks:
            tasks = [{
                "task_index": 0,
                "task": "Merged dataset task",
            }]
        
        with open(meta_dir / "tasks.jsonl", 'w', encoding='utf-8') as f:
            for task in tasks:
                # 如果有 task_description 字段，改为 task
                if 'task_description' in task and 'task' not in task:
                    task['task'] = task['task_description']
                    del task['task_description']
                # 确保 task 字段存在
                if 'task' not in task:
                    task['task'] = "Unknown task"
                f.write(json.dumps(task, ensure_ascii=False) + '\n')
    
    def _save_episode_stats(self, meta_dir: Path, stats: List[Dict]):
        """保存 episodes_stats.jsonl（已更新 episode_index）"""
        with open(meta_dir / "episodes_stats.jsonl", 'w', encoding='utf-8') as f:
            for stat in stats:
                f.write(json.dumps(stat, ensure_ascii=False) + '\n')


def merge_lerobot(params):
    files = params["files"]
    taskId = params["taskId"]
    DATASET_PATHS = []
    download_files = []
    for bucket_name, object_name, fileId in files:
        path = download_lerobot(bucket_name, object_name)
        download_files.append((path, object_name, fileId))
        # DATASET_PATHS.append(path)
    
    
    # file1 = Path("download") / "uav/uploads/test" / "20250717_DualPiper_Pen_02_p1"
    # file2 = Path("download") / "uav/uploads/test" / "20250717_DualPiper_Pen_02_p2"
    # file3 = Path("download") / "uav/uploads/datalist" / "mcap_0"
    
    # # 要合并的数据集路径列表
    # DATASET_PATHS = [
    #     file1,
    #     file2,
    #     file3,
    #     # 可以添加更多
    # ]

    log = MemoryLog() 
    log.info(f"任务：{taskId}，合并文件：")
    for path, object_name, fileId in download_files:
        DATASET_PATHS.append(path)
        log.info(f"fileId:{fileId}->原始：{object_name}-> 缓存{path}")
    
    # 合并后的输出路径
    guid = uuid.uuid4().hex
    output_path = Path("cache") / f"merged_{guid}"
    OUTPUT_PATH = output_path
    
    # 是否覆盖已有输出
    OVERWRITE = True
    
    # =============================================
    try:
        # 任务状态 1 未开始 2 已开始 3 任务完成 4 失败
        param = {
            "c_renwuzhuangtai": 2
        }
        repoOther.update_merge_task_status(taskId, param)
        merger = LeRobotMergerV21(log)
        merger.merge_datasets(
            dataset_paths=DATASET_PATHS,
            output_path=OUTPUT_PATH,
            overwrite=OVERWRITE
        )

        # 上传
        
        bucket_name = "uav"
        now = datetime.now().strftime("%Y%m%d_%H%M%S")
        object_name = Path(f"merged_{guid}") / f"merged-{now}.tar.gz"
        log.info(f"开始上传：{OUTPUT_PATH}")
        position = upload_file(bucket_name, object_name, OUTPUT_PATH)
        param = {
            "c_renwuzhuangtai": 3,
            "c_wenjianweizhi": position
        }
        repoOther.update_merge_task_status(taskId, param)
        log.info(f"任务：{taskId}合并完成")
        repoOther.insert_log(taskId, log.get_logs())
    except Exception as e:
        log.info(f"合并失败. {e}")
        param = {
            "c_renwuzhuangtai": 4
        }
        repoOther.update_merge_task_status(taskId, param)
        repoOther.insert_log(taskId, log.get_logs())
        return
    
