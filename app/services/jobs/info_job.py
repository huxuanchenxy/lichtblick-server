# -*- coding: utf-8 -*-
"""读取 mcap 文件信息（时长、大小、话题列表等）的 Job。

  InfoJob.run
    -> _download                  从 MinIO 拉到本地缓存
    -> to_mcap                    .bag 先转 .mcap（同 normalize_job）
    -> probe_mcap(local, log)     统计元信息、提取图像 topic 首帧并上传，逐行写窗口日志
      返回值会被 JobRepo.succeed 回写到本任务的 jobParams，
      后续任务 / 前端通过 GET /other/jobs 直接读到。
      字段：
        size              文件大小（字节）
        startTime / endTime 首末消息时间（log_time，秒）
        durationSec       时长（秒）
        messageCount      消息总数
        topicCount        话题数
        topics            [{
                              "topic": "/joint_states",
                              "schema": "sensor_msgs/msg/JointState",
                              "messageCount": 1250,
                              "startTime": ..., "endTime": ...,
                              "durationSec": ...,
                              "hz": 29.8
                          }, ...]
        firstFrames       Image / CompressedImage 话题首帧图片上传结果
"""
import json
import re
from pathlib import Path

import cv2
import numpy as np
import requests
from mcap.reader import make_reader
from mcap_ros1.decoder import DecoderFactory as ROS1DecoderFactory
from mcap_ros2.decoder import DecoderFactory as ROS2DecoderFactory

from app.constants import JobType
from app.services.jobs.base import FatalError, Job, SoftError

_NS = 1_000_000_000.0
PICTURE_UPLOAD_URL = "http://10.89.33.94:8686/picture/upload"
_DECODER_FACTORIES = (ROS2DecoderFactory(), ROS1DecoderFactory())


def _sec(ns: int) -> float:
    """纳秒 -> 秒（保留微秒精度）。"""
    return round(ns / _NS, 6)


def _is_image_schema(schema_name: str) -> bool:
    """判断 schema 是否为 sensor_msgs 的 Image / CompressedImage（兼容 ROS1 / ROS2）。"""
    short = (schema_name or "").rsplit("/", 1)[-1].rsplit(".", 1)[-1]
    return short in ("Image", "CompressedImage")


def _decode_message(channel, schema, data: bytes):
    """用 ROS2 / ROS1 解码器解出单条消息，不依赖整文件解码遍历。"""
    for factory in _DECODER_FACTORIES:
        decoder = factory.decoder_for(channel.message_encoding, schema)
        if decoder is not None:
            return decoder(data)
    return None


def _image_to_png(msg) -> bytes | None:
    """CompressedImage / Image -> PNG 字节；不支持的编码返回 None。"""
    if hasattr(msg, "format") and hasattr(msg, "data"):
        bgr = cv2.imdecode(np.frombuffer(msg.data, dtype=np.uint8), cv2.IMREAD_COLOR)
    elif hasattr(msg, "encoding") and hasattr(msg, "height") and hasattr(msg, "width"):
        h, w = int(msg.height), int(msg.width)
        encoding = msg.encoding
        if encoding in ("rgb8", "bgr8", "rgba8", "bgra8"):
            channels = 4 if encoding.endswith("a8") else 3
            arr = np.frombuffer(msg.data, dtype=np.uint8).reshape(h, w, channels)
            if channels == 4:
                code = cv2.COLOR_RGBA2BGR if encoding.startswith("rgb") else cv2.COLOR_BGRA2BGR
                bgr = cv2.cvtColor(arr, code)
            elif encoding.startswith("rgb"):
                bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
            else:
                bgr = arr
        elif encoding == "mono8":
            bgr = np.frombuffer(msg.data, dtype=np.uint8).reshape(h, w)
        elif encoding == "16UC1":
            arr16 = np.frombuffer(msg.data, dtype=np.uint16).reshape(h, w)
            bgr = (arr16 >> 8).astype(np.uint8)
        else:
            return None
    else:
        return None

    if bgr is None:
        return None
    ok, buf = cv2.imencode(".png", bgr)
    return buf.tobytes() if ok else None


def _frame_key(topic: str) -> str:
    """由 topic 生成上传用的文件名（如 ob_camera_01_color_image_raw_compressed.png）。"""
    name = re.sub(r"[^A-Za-z0-9_-]+", "_", topic.strip("/"))
    return f"{name or 'frame'}.png"


def _format_duration(seconds) -> str:
    """时长秒数 -> 可读字符串（与 upload_tool.upload.format_duration 口径一致）。"""
    sec = float(seconds or 0)
    if sec <= 0:
        return "0秒"
    hours = int(sec // 3600)
    minutes = int((sec % 3600) // 60)
    remain = sec % 60
    secs = int(remain)
    ms = int((remain - secs) * 1000)
    parts = []
    if hours > 0:
        parts.append(f"{hours}小时")
    if minutes > 0:
        parts.append(f"{minutes}分钟")
    parts.append(f"{secs}.{ms:03d}秒" if ms > 0 else f"{secs}秒")
    return " ".join(parts)


def _upload_picture(key: str, png_bytes: bytes, log) -> dict:
    """POST multipart/form-data 上传首帧图片，返回接口 JSON 并打印到窗口日志。"""
    resp = requests.post(
        PICTURE_UPLOAD_URL,
        data={"key": key},
        files={"file": (key, png_bytes, "image/png")},
        timeout=30,
    )
    try:
        body = resp.json()
    except ValueError:
        body = {"raw": resp.text}
    log.info(f"首帧图片上传：{key} status={resp.status_code} 返回={json.dumps(body, ensure_ascii=False)}")
    return body


def probe_mcap(local_path, log) -> dict:
    """读取 mcap 元信息，返回 dict（字段见模块注释），并把完整结果逐行写入窗口日志。

    只遍历消息记录头（schema / channel / log_time），不解码非图像消息体；
    时间为 log_time（纳秒）换算成秒，hz 按该话题 messageCount / durationSec 计算。
    """
    path = Path(local_path)
    if not path.is_file():
        raise FileNotFoundError(f"文件不存在: {path}")

    size = path.stat().st_size
    total = 0
    min_ns = None
    max_ns = None
    topics_stat = {}
    first_image_frames = {}  # topic -> (schema, channel, raw_data, log_time)

    with path.open("rb") as f:
        reader = make_reader(f)
        for schema, channel, message in reader.iter_messages():
            t = message.log_time
            total += 1
            if min_ns is None or t < min_ns:
                min_ns = t
            if max_ns is None or t > max_ns:
                max_ns = t

            topic = channel.topic
            item = topics_stat.get(topic)
            if item is None:
                item = {
                    "topic": topic,
                    "messageCount": 0,
                    "startNs": t,
                    "endNs": t,
                    "schemas": set(),
                }
                topics_stat[topic] = item
            if schema is not None and schema.name:
                item["schemas"].add(schema.name)
            item["messageCount"] += 1
            if t < item["startNs"]:
                item["startNs"] = t
            if t > item["endNs"]:
                item["endNs"] = t

            # 只留每个图像 topic 的首帧原始字节，遍历结束后单独解码上传
            if schema is not None and _is_image_schema(schema.name) and topic not in first_image_frames:
                first_image_frames[topic] = (schema, channel, message.data, t)

    topics = []
    for item in sorted(topics_stat.values(), key=lambda x: x["topic"]):
        duration_ns = item["endNs"] - item["startNs"]
        duration = duration_ns / _NS
        count = item["messageCount"]
        topics.append({
            "topic": item["topic"],
            "schema": ",".join(sorted(item["schemas"])),
            "messageCount": count,
            "startTime": _sec(item["startNs"]),
            "endTime": _sec(item["endNs"]),
            "durationSec": round(duration, 6),
            "hz": round(count / duration, 3) if duration > 0 else 0.0,
        })

    info = {
        "size": size,
        "startTime": _sec(min_ns) if total else None,
        "endTime": _sec(max_ns) if total else None,
        "durationSec": round((max_ns - min_ns) / _NS, 6) if total else 0.0,
        "messageCount": total,
        "topicCount": len(topics),
        "topics": topics,
    }

    # 完整逐行输出到窗口日志（不截断话题），便于先核对取到的内容
    log.info(
        f"mcap 信息：{path.name} size={info['size']} 字节, "
        f"startTime={info['startTime']}, endTime={info['endTime']}, "
        f"durationSec={info['durationSec']}, messageCount={info['messageCount']}, "
        f"topicCount={info['topicCount']}"
    )
    for topic in topics:
        log.info(f"mcap topic：{json.dumps(topic, ensure_ascii=False)}")

    # 图像话题首帧解码 + 上传，接口返回逐行打印到窗口日志
    first_frames = []
    for topic, (schema, channel, raw_data, ts_ns) in sorted(first_image_frames.items()):
        key = _frame_key(topic)
        try:
            ros_msg = _decode_message(channel, schema, raw_data)
            png = _image_to_png(ros_msg) if ros_msg is not None else None
            if png is None:
                log.info(f"首帧图片解码失败：{topic} schema={schema.name} encoding={getattr(ros_msg, 'encoding', '')}")
                continue
            result = _upload_picture(key, png, log)
            data = result.get("data") or {}
            if data.get("url"):
                first_frames.append({"name": data.get("name") or key, "url": data["url"]})
        except Exception as e:
            log.info(f"首帧图片处理失败：{topic} {type(e).__name__}: {e}")

    if first_image_frames:
        log.info(f"首帧图片列表：{json.dumps(first_frames, ensure_ascii=False)}")
    info["firstFrames"] = first_frames
    return info


class InfoJob(Job):
    """读取 mcap 元信息（时长、大小、话题等），结果写回本任务 jobParams。"""
    job_type = JobType.INFO
    max_running = 2
    lease_seconds = 1800

    def run(self, job, log):
        params = job.get("jobParams") or {}
        bucket = params.get("bucket")
        object_key = params.get("mcapObjectKey") or params.get("objectKey")
        if not bucket or not object_key:
            raise FatalError("任务参数缺少 bucket / objectKey")

        log.info(f"job：{job}")
        log.info(f"读取文件信息：{bucket}/{object_key}")
        try:
            from app.services.jobs.normalize_job import _download, to_mcap
            local = _download(bucket, object_key)
            mcap_path = to_mcap(local)
        except (FileNotFoundError, OSError) as e:
            raise SoftError(f"读取信息时下载文件失败：{e}") from e
        except (SoftError, FatalError):
            raise
        except Exception as e:
            raise FatalError(f"读取信息时转换文件失败：{e}") from e

        try:
            info = probe_mcap(mcap_path, log)
        except (FileNotFoundError, OSError) as e:
            raise SoftError(f"读取 mcap 信息失败：{e}") from e
        except Exception as e:
            raise FatalError(f"解析 mcap 信息异常：{e}") from e

        # 用 job 上的 mdDatalistId 把首帧图片列表与时长回填到 t_datalist
        datalist_id = job.get("mdDatalistId")
        pictures = info.get("firstFrames") or []
        updates = {}
        if pictures:
            updates["c_suolvetu"] = json.dumps(pictures, ensure_ascii=False)
        size = info.get("size")
        if size is not None:
            updates["c_wenjiandaxiao"] = round(int(size) / 1024 / 1024, 2)
        duration_sec = info.get("durationSec")
        if duration_sec is not None:
            duration_sec = round(float(duration_sec), 3)
            updates["c_shujushichang"] = duration_sec
            updates["c_wenjianshichang"] = _format_duration(duration_sec)
        if datalist_id and updates:
            try:
                from app.repos.datalist_repo import DataListRepo
                affected = DataListRepo().update_info_by_datalist_id(datalist_id, updates)
                log.info(
                    f"信息回填 t_datalist：mdDatalistId={datalist_id} "
                    f"字段={list(updates.keys())} 图片数={len(pictures)} "
                    f"大小={size}字节 时长={duration_sec}秒 影响行数={affected}"
                )
            except Exception as e:
                log.info(f"信息回填 t_datalist 失败：{datalist_id} {type(e).__name__}: {e}")
            try:
                from app.repos.shujutopic_repo import ShujutopicRepo
                created_by = job.get("createdBy") or params.get("userid") or ""
                inserted = ShujutopicRepo().replace_topics(
                    datalist_id, info.get("topics") or [], created_by=created_by)
                log.info(
                    f"topic 回填 t_shujutopic：mdDatalistId={datalist_id} "
                    f"topic数={inserted}"
                )
            except Exception as e:
                log.info(f"topic 回填 t_shujutopic 失败：{datalist_id} {type(e).__name__}: {e}")
        elif not pictures:
            log.info("无图像话题首帧，跳过 c_suolvetu 回填")

        return info
