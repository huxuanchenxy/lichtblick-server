from enum import IntEnum

class ConvertStatus(IntEnum):
    PENDDING = 1    # 未开始
    PROCESSING = 2 # 已开始
    SUCCESS = 3      # 任务完成
    FAILED = 4      # 失败

class QualityStatus(IntEnum):
    UNCHECK = 1    # 未质检
    PROCESSING = 2 # 质检中
    SUCCESS = 3      # 质检通过
    FAILED = 4      # 未通过

class TopicType(IntEnum):
    UNKONWN = 0    # 未知
    STATE = 1 # 状态
    ACTION = 2 # 行为
    IMAGE = 3 # 图像

class TaskType(IntEnum):
    UNKONWN = 0    # 未知
    LEROBOT = 2 # 
    HDF5 = 3 # 
    