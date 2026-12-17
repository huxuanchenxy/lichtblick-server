# -*- coding: utf-8 -*-
"""mcap 质检 Job（自带完整调用链）。

  QualityJob.run
    -> _download          从 MinIO 拉到本地缓存
    -> check_file        只处理 mcap；.bag 由上一环 normalize 转好并回填 mcapObjectKey
         -> McapChecker.parse_mcap   逐条解码 MCAP（ROS1 + ROS2）
         -> McapChecker.run          按 DEFAULT_RULES 检查每个话题

传入的不是 mcap 时（.bag 没走到 normalize 就轮到质检）视为数据异常：
抛 FatalError，不重试、级联终止后续任务，同时防止「一个 `.bag` 被质检反复转换」。

检查规则（与老 macp_quality 的 DEFAULT_RULES 等价）：
  - jointState / JointTrajectory / PoseStamped / TwistStamped 的录制时长 >= 5 秒；
  - 上述四类话题的时间戳回退次数 <= 5。
规则用生成式拼出来，避免复制 8 份同样的 dict。

只做业务：不下载以外的 IO、不写状态表；未通过抛 FatalError（不重试并级联终止 convert）。
"""
import operator
import re
from io import BytesIO
from pathlib import Path

from mcap.reader import make_reader
from mcap_ros1.decoder import DecoderFactory as ROS1DecoderFactory
from mcap_ros2.decoder import DecoderFactory as ROS2DecoderFactory

from app.constants import JobType
from app.services.jobs.base import FatalError, Job, SoftError
from app.services.jobs.normalize_job import _download

# ---------------------------------------------------------------- 指标
def record_duration_sec(messages) -> float:
    """话题第一帧到最后一帧的时长（秒），优先用 header.stamp，其次 log_time。"""
    timestamps = _timestamps(messages)
    return (max(timestamps) - min(timestamps)) / 1_000_000_000.0


def timestamp_monotonic_violations(messages) -> int:
    """时间戳回退（后一帧早于前一帧）的次数。"""
    timestamps = _timestamps(messages)
    if len(timestamps) < 2:
        return 0
    return sum(1 for i in range(1, len(timestamps)) if timestamps[i] < timestamps[i - 1])


def _timestamps(messages):
    timestamps = [msg["timestamp"] for msg in messages if msg["timestamp"] is not None]
    if not timestamps:
        timestamps = [msg["log_time"] for msg in messages]
    return timestamps


# ---------------------------------------------------------------- 规则
_WATCHED_SCHEMAS = ("jointState", "JointTrajectory", "PoseStamped", "TwistStamped")


def _rule(op, metric, pattern, value):
    return {
        "op": op,
        "type": "numeric",
        "scope": {"type": "schema", "pattern": pattern},
        "value": value,
        "metric": metric,
        "severity": "error",
    }


DEFAULT_RULES = [{
    "name": "default quality",
    "thresholds": [_rule(">=", "record_duration_sec", p, 5) for p in _WATCHED_SCHEMAS]
                + [_rule("<=", "timestamp_monotonic_violations", p, 5) for p in _WATCHED_SCHEMAS],
}]


# ---------------------------------------------------------------- 检查器
class McapChecker:
    def __init__(self, mcap_path, log):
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

    def parse_mcap(self) -> dict:
        """解析 MCAP，返回 {topic: {"schema_name", "messages": [...]}}。"""
        self.log.info(f"开始解析文件: {self.mcap_path}")
        with open(self.mcap_path, "rb") as f:
            data = f.read()
        reader = make_reader(BytesIO(data),
                             decoder_factories=[ROS2DecoderFactory(), ROS1DecoderFactory()])

        topic_data = {}
        for schema, channel, message, ros_msg in reader.iter_decoded_messages():
            topic = channel.topic
            item = topic_data.setdefault(topic, {"schema_name": schema.name, "messages": []})
            timestamp_ns = None
            if hasattr(ros_msg, "header") and hasattr(ros_msg.header, "stamp"):
                stamp = ros_msg.header.stamp
                if hasattr(stamp, "secs"):  # ROS1
                    timestamp_ns = stamp.secs * 1_000_000_000 + stamp.nsecs
                else:                        # ROS2
                    timestamp_ns = stamp.sec * 1_000_000_000 + stamp.nanosec
            item["messages"].append({
                "timestamp": timestamp_ns,
                "log_time": message.log_time,
                "message": ros_msg,
            })
        return topic_data

    @staticmethod
    def _match(topic, schema, scope) -> bool:
        kind = scope["type"]
        if kind == "all":
            return True
        target = (schema or "") if kind == "schema" else topic
        return bool(re.search(scope["pattern"], target, re.IGNORECASE))

    def run(self, rules) -> bool:
        topic_data = self.parse_mcap()
        failed_topics = []
        for topic, data in topic_data.items():
            passed = True
            for rule in rules:
                for item in rule["thresholds"]:
                    if item["type"] != "numeric":
                        continue
                    if not self._match(topic, data["schema_name"], item["scope"]):
                        continue
                    metric = item["metric"]
                    if metric == "record_duration_sec":
                        value = record_duration_sec(data["messages"])
                    elif metric == "timestamp_monotonic_violations":
                        value = timestamp_monotonic_violations(data["messages"])
                    else:
                        continue
                    ok = self.ops[item["op"]](value, item["value"])
                    passed = passed and ok
                    self.log.info(
                        f"{topic} 匹配{rule['name']}-{metric}:{value} "
                        f"{item['op']} {item['value']}。 通过：{ok}"
                    )
            if not passed:
                failed_topics.append(topic)

        final_result = not failed_topics
        if failed_topics:
            self.log.info(f"未通过的话题：{', '.join(failed_topics)}")
        self.log.info(f"检测结果：{final_result}")
        return final_result


def check_file(local_path, log, rules=None) -> bool:
    """质检纯函数：输入本地 mcap 文件，返回是否通过。

    只收 mcap：.bag 由上一环 normalize 转好并回填 mcapObjectKey，这里不再重复转换。
    """
    path = Path(local_path)
    if path.suffix.lower() == ".bag":
        raise FatalError(f"质检收到 .bag，前置 normalize 未生效：{path.name}")
    return McapChecker(path, log).run(rules or DEFAULT_RULES)


# ---------------------------------------------------------------- Job
class QualityJob(Job):
    """mcap 质检，未通过抛 FatalError（不重试，级联终止 convert）。"""
    job_type = JobType.QUALITY
    max_running = 3
    lease_seconds = 1800

    def run(self, job, log):
        params = job.get("jobParams") or {}
        bucket = params.get("bucket")
        # normalize 成功后会把 mcapObjectKey 回填进来
        object_key = params.get("mcapObjectKey") or params.get("objectKey")
        if not bucket or not object_key:
            raise FatalError("任务参数缺少 bucket / objectKey")

        log.info(f"下载 {bucket}/{object_key}")
        try:
            local = _download(bucket, object_key)
            passed = check_file(str(local), log)
        except (FileNotFoundError, OSError) as e:
            raise SoftError(f"质检读取文件失败：{e}") from e
        except (SoftError, FatalError):
            raise
        except Exception as e:
            raise FatalError(f"质检异常：{e}") from e

        if not passed:
            raise FatalError("质检未通过")
        log.info(f"质检通过：{bucket}/{object_key}")
        return {"qualityPassed": True, "qualityObjectKey": object_key}
