from enum import IntEnum

class QualityStatus(IntEnum):
    UNCHECK = 1    # 未质检
    PROCESSING = 2 # 质检中
    SCUCESS = 3      # 质检通过
    FAILED = 4      # 未通过