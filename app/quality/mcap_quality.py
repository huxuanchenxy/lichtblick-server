#!/usr/bin/env python3
"""
MCAP 文件质量检查工具 - 每个文件一行记录，包含完整日志
"""

import sys
import logging

from pathlib import Path
from datetime import datetime

import re
import operator
from io import BytesIO
from mcap.reader import make_reader
from mcap_ros1.decoder import DecoderFactory as ROS1DecoderFactory
from mcap_ros2.decoder import DecoderFactory as ROS2DecoderFactory

from app.utils.memory_log import MemoryLog
from app.constants import QualityStatus
from app.utils.download_minio import download_file_width_cache
from app.repos import OtherRepo
from app.utils.ros_bag import bag_to_mcap

repoOther = OtherRepo()
def record_duration_sec(messages):
    timestamps = [msg["timestamp"] for msg in messages if msg["timestamp"] is not None]    
    if not timestamps:
        timestamps = [msg["log_time"] for msg in messages]

    start_time = min(timestamps)
    end_time = max(timestamps)
    duration_sec = (end_time - start_time) / 1_000_000_000.0
    
    return duration_sec

def timestamp_monotonic_violations(messages):
    timestamps = [msg["timestamp"] for msg in messages if msg["timestamp"] is not None]      
    if not timestamps:
        timestamps = [msg["log_time"] for msg in messages]

    if len(timestamps) < 2:
            return 0
        
    rollback_positions = []
    for i in range(1, len(timestamps)):
        if timestamps[i] < timestamps[i-1]:
            rollback_positions.append(i)
    
    return len(rollback_positions)
    
class McapChecker:
    def __init__(self, mcap_path: str, log):
        self.mcap_path = Path(mcap_path)
        self.log = log
        if not self.mcap_path.exists():
            raise FileNotFoundError(f"文件不存在: {mcap_path}")
        self.ops = {
            ">": operator.gt,
            ">=": operator.ge,
            "<": operator.lt,
            "<=": operator.le,
            "==": operator.eq,
            "!=": operator.ne,
        }
    
    def parse_mcap(self) -> None:
        """解析 MCAP 文件"""
        self.log.info(f"开始解析文件: {self.mcap_path}")
        
        try:
            with open(self.mcap_path, "rb") as f:
                data = f.read()

            reader = make_reader(BytesIO(data), decoder_factories=[ROS2DecoderFactory(), ROS1DecoderFactory()])
            topic_data = {}
            for schema, channel, message, ros_msg in reader.iter_decoded_messages():
                topic_name = channel.topic
                if topic_name not in topic_data:
                    topic_data[topic_name] = {
                        "schema_name": schema.name,
                        "messages": []
                    }
                log_time = message.log_time
                
                if hasattr(ros_msg, 'header') and hasattr(ros_msg.header, 'stamp'):
                    stamp = ros_msg.header.stamp
                    if hasattr(stamp, 'secs'):
                        timestamp_ns = stamp.secs * 1_000_000_000 + stamp.nsecs
                    else:
                        timestamp_ns = stamp.sec * 1_000_000_000 + stamp.nanosec
                    topic_data[topic_name]["messages"].append({
                        "timestamp": timestamp_ns,
                        "log_time": log_time,
                        "message": ros_msg
                    })
                
            return topic_data

        except Exception as e:
            self.log.info(f"解析文件时出错: {e}")
            raise
    
    def match_topic(self, topic, schema, scope):
        type = scope["type"]
        if type == "all":
            return True
        elif type == "schema":
            return re.search(scope["pattern"], schema, re.IGNORECASE)
        else:
            return re.search(scope["pattern"], topic, re.IGNORECASE)

    def run(self, rules):
        topic_data = self.parse_mcap()
        for topic, data in topic_data.items():
            data["quality"] = True
            for rule in rules:
                thresholds = rule["thresholds"]
                for item in thresholds:
                    if item["type"] == "numeric":
                        matched = self.match_topic(topic, data["schema_name"], item["scope"])
                        if matched:
                            if item["metric"] == "record_duration_sec":
                                value = record_duration_sec(data["messages"])
                            elif item["metric"] == "timestamp_monotonic_violations":
                                value = timestamp_monotonic_violations(data["messages"])
                            op = item["op"]
                            target_value = item["value"]
                            result = self.ops[op](value, target_value)
                            data["quality"] = data["quality"] and result
                            self.log.info(f"{topic} 匹配{rule["name"]}-{item["metric"]}:{value} {op} {target_value}。 通过：{result}")
        
        final_result = True
        for data in topic_data.values():
            if not data["quality"]:
                final_result = False
                break
        
        self.log.info(f"检测结果：{final_result}")
        return final_result

def is_ros_file(filepath):
    ori = Path(filepath)
    suffix = ori.suffix
    return suffix == ".bag" or suffix == ".mcap"
    
def macp_quality(params):
    fileid = params["fileid"]
    bucket_name = params["bucket_name"]
    object_name = params["object_name"]
    log = MemoryLog()

    try:
        if not is_ros_file(object_name):
            log.info(f"质检：{bucket_name}/{object_name}")
            repoOther.update_quality_task_status(fileid, QualityStatus.SUCCESS);
            repoOther.insert_log(fileid, log.get_logs())
            return
        repoOther.update_quality_task_status(fileid, QualityStatus.PROCESSING);

        log.info(f"开始质检：{bucket_name}/{object_name}")
        file_path = download_file_width_cache(bucket_name, object_name)
        rules = [
            {
                "name": "default quality",
                "thresholds": [
                    {
                        "op": ">=",
                        "type": "numeric",
                        "scope": {
                            "type": "schema",
                            "pattern": "jointState"
                        },
                        "value": 5,
                        "metric": "record_duration_sec",
                        "severity": "error"
                    },{
                        "op": ">=",
                        "type": "numeric",
                        "scope": {
                            "type": "schema",
                            "pattern": "JointTrajectory"
                        },
                        "value": 5,
                        "metric": "record_duration_sec",
                        "severity": "error"
                    },{
                        "op": ">=",
                        "type": "numeric",
                        "scope": {
                            "type": "schema",
                            "pattern": "PoseStamped"
                        },
                        "value": 5,
                        "metric": "record_duration_sec",
                        "severity": "error"
                    },{
                        "op": ">=",
                        "type": "numeric",
                        "scope": {
                            "type": "schema",
                            "pattern": "TwistStamped"
                        },
                        "value": 5,
                        "metric": "record_duration_sec",
                        "severity": "error"
                    }, {
                        "op": "<=",
                        "type": "numeric",
                        "scope": {
                            "type": "schema",
                            "pattern": "jointState"
                        },
                        "value": 5,
                        "metric": "timestamp_monotonic_violations",
                        "severity": "error"
                    }, {
                        "op": "<=",
                        "type": "numeric",
                        "scope": {
                            "type": "schema",
                            "pattern": "JointTrajectory"
                        },
                        "value": 5,
                        "metric": "timestamp_monotonic_violations",
                        "severity": "error"
                    }, {
                        "op": "<=",
                        "type": "numeric",
                        "scope": {
                            "type": "schema",
                            "pattern": "PoseStamped"
                        },
                        "value": 5,
                        "metric": "timestamp_monotonic_violations",
                        "severity": "error"
                    }, {
                        "op": "<=",
                        "type": "numeric",
                        "scope": {
                            "type": "schema",
                            "pattern": "TwistStamped"
                        },
                        "value": 5,
                        "metric": "timestamp_monotonic_violations",
                        "severity": "error"
                    }
                ]
            }
        ]
        
        file_path = bag_to_mcap(file_path)

        # 创建检查器
        checker = McapChecker(file_path, log)
        # 运行检查
        result = checker.run(rules)
        status = QualityStatus.SUCCESS if result else QualityStatus.FAILED
        repoOther.update_quality_task_status(fileid, status);
        repoOther.insert_log(fileid, log.get_logs())
        
    except Exception as e:
        log.info(f"运行错误：{e}")
        repoOther.update_quality_task_status(fileid, QualityStatus.FAILED);
        repoOther.insert_log(fileid, log.get_logs())

# rules = [
#     {
#         "name": "帧回退",
#         "thresholds": [
#             {
#                 "op": ">=", // <=, ==
#                 "type": "numeric",
#                 "scope": {
#                     "type": "all" // topic, schema
#                 },
#                 "value": 3,
#                 "metric": "record_duration_sec", // timestamp_monotonic_violations
#                 "severity": "error"
#             },
#             {
#                 "type": "topic_required",
#                 "topic": "/topic_test",
#                 "severity": "error"
#             }
#         ]
#     }
# ]

if __name__ == "__main__":
    macp_quality()