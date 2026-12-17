import numpy as np

# from rosbags.highlevel import AnyReader
# from rosbags.typesys import Stores, get_typestore
from pathlib import Path
import subprocess
import platform

def get_architecture():
    """获取 CPU 架构"""
    machine = platform.machine().lower()
    
    if machine in ('amd64', 'x86_64', 'x64'):
        return 'x86_64'
    elif machine in ('i386', 'i486', 'i586', 'i686'):
        return 'x86_32'
    elif machine in ('arm64', 'aarch64'):
        return 'arm64'
    elif machine in ('arm', 'armv7l', 'armv6l'):
        return 'arm32'
    else:
        return machine

def get_mcap_command():
    """根据操作系统获取 mcap 命令"""
    system = platform.system()
    arch = get_architecture()
    exe = None
    if system == 'Windows' and arch == "x86_64":
        exe = 'mcap-windows-amd64.exe'
    elif system == 'Linux' and arch == "x86_64":
        exe = 'mcap-linux-amd64'
    else:
        raise RuntimeError(f"不支持的操作系统: {system}-{arch}")
    return f"bag2mcap/{exe}"
    
def bag_to_mcap(filepath):
    ori = Path(filepath)
    suffix = ori.suffix
    if suffix == ".bag":
        exe = get_mcap_command()
        output_path = ori.with_suffix('.mcap')
        result = subprocess.run([exe, 'convert', filepath, output_path])
        # 检查执行结果
        if result.returncode == 0:
            return output_path
        else:
            raise RuntimeError(f"执行失败，错误码: {result.returncode}")
    else:
        return filepath


# ---------------------------------------------------------- 纯函数版（供 Job 调用）
def to_mcap(src_path, out_path=None):
    """.bag -> .mcap，支持指定输出路径；非 .bag 原样返回。

    与 bag_to_mcap 的区别：输出文件放哪由调用方决定（Job 需要写到独立目录再上传），
    失败抛 RuntimeError，不打印、不写状态。
    """
    src = Path(src_path)
    if src.suffix.lower() != ".bag":
        return src
    exe = get_mcap_command()
    out = Path(out_path) if out_path else src.with_suffix('.mcap')
    out.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run([exe, 'convert', str(src), str(out)])
    if result.returncode != 0:
        raise RuntimeError(f"bag 转 mcap 失败，错误码: {result.returncode}")
    return out


def detect_file_format(filepath):
    """检测文件格式：返回 'rosbag' 或 'mcap'"""
    with open(filepath, 'rb') as f:
        magic = f.read(8)
        if magic == b'#ROSBAG ':  # ROS1 bag
            return 'rosbag'
        elif magic[:5] == b'\x89MCAP':  # MCAP 格式
            return 'mcap'
        elif magic == b'#ROSBAG2':  # ROS2 bag (sqlite3)
            return 'rosbag2'
        else:
            # 尝试作为 MCAP 读取
            return 'mcap'

# def read_ros_bag(filepath):
#     typestore = get_typestore(Stores.LATEST)

#     with AnyReader([filepath], default_typestore=typestore) as reader:
#         # 打印所有连接（话题）信息
#         for connection in reader.connections:
#             print(f"Topic: {connection.topic}, Type: {connection.msgtype}")
        
#         # 获取特定话题（例如 '/tf'）的连接，如果留空则读取所有
#         connections = [conn for conn in reader.connections if conn.topic == 'io_teleop/target_gripper_status']
#         # connections = reader.connections
#         connections = [conn for conn in reader.connections]
        
#         topic_data = {}
#         breakpoint()
#         # 遍历消息
#         try:
#             for connection in reader.connections:
                
#                 if connection.topic != "io_teleop/target_gripper_status":
#                     continue
#                 print(f"开始%%%%%%%%%%%{connection.topic}")
#                 for connection1, log_time, rawdata in reader.messages(connections=[connection]):
#                     # 将原始数据反序列化为 Python 消息对象
#                     msg = reader.deserialize(rawdata, connection1.msgtype)
#                     topic_name = connection1.topic
#                     print(f"====={topic_name}：{connection.topic}")
#                     if topic_name not in topic_data:
#                         topic_data[topic_name] = {
#                             "schema_name": connection1.msgtype,
#                             "messages": []
#                         }
#                     # 存储消息和时间戳
#                     timestamp_ns = None
#                     if hasattr(msg, 'header') and hasattr(msg.header, 'stamp'):
#                         stamp = msg.header.stamp
#                         timestamp_ns = stamp.sec * 1_000_000_000 + stamp.nanosec
                    
#                     topic_data[topic_name]["messages"].append({
#                         "timestamp": timestamp_ns,
#                         "log_time": log_time,
#                         "message": msg
#                     })
#                 print(f"结束%%%%%%%%%%%{connection.topic}")
#         except Exception as e:
#             breakpoint()
#             print(e)
#         breakpoint()
#         return topic_data

# def read_ros_file(filepath):
#     format = detect_file_format(filepath)
#     if format == "rosbag":
#         read_ros_bag(filepath)
#     elif format == "mcap":
#         read_ros_bag(filepath)