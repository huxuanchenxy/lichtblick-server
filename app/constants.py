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

# ---------------- 统一任务表 t_shujujob ----------------
class JobStatus(IntEnum):
    PENDING = 1     # 待处理（可被认领）
    PROCESSING = 2  # 处理中（已持有租约）
    SUCCESS = 3     # 成功
    FAILED = 4      # 失败（重试超限或被前置任务级联终止）
    CANCELED = 5    # 取消

class JobType:
    """任务类型：t_shujujob.jobType 的取值（字符串，便于扩展）。"""
    NORMALIZE = "normalize"  # 非 mcap 转 mcap
    INFO = "info"            # 读取 mcap 元信息（时长/大小/话题）
    QUALITY = "quality"      # mcap 质检
    CONVERT = "convert"      # mcap 转 LeRobot / HDF5
    MERGE = "merge"          # 多数据集合并

FILE_TYPE_MCAP = "mcap"
