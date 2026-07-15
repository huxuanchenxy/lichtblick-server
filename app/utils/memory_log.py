
import logging
from datetime import datetime
import json

class MemoryLog:
    def __init__(self):
        self.log_lines = []
    
    def _log(self, message: str, level: str = "INFO"):
        """收集日志信息"""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log_entry = f"[{timestamp}] [{level}] {message}"
        self.log_lines.append(log_entry)
        
        logging.info(message)
    
    def info(self, message: str):
        self._log(message, "INFO")
    
    def debug(self, message: str):
        self._log(message, "DEBUG")
    
    def get_logs(self):
        content = json.dumps(self.log_lines)
        return content