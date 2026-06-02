import os
import time
from datetime import datetime
import json
import uuid

from app.db import db
from app.models import Options, Skill, DataProcessTask, ConvertedFiles, Device
from sqlalchemy import text

class OtherRepo:
    def get_Objects(self):
        data = db.session.query(Options).filter(Options.fieldName == "caozuowuti").all()
        return data
    
    def get_Targets(self):
        data = db.session.query(Options).filter(Options.fieldName == "caozuomubiao").all()
        return data
    
    def get_Skills(self):
        data = db.session.query(Skill).filter(Skill.isDeleted == 0).all()
        return data
    
    def get_device_config(self, id):
        config = {
        }
        
        # 基本信息
        # device = db.session.query(Device).filter_by(isDeleted = 0, shebeiliebiaoId=id).first()
        sql_device_config = text("""
            SELECT c_shebeimingcheng, c_sampling_freq, c_min_episode_length, c_image_width, c_image_height, c_state_topic, c_state_msg_type, c_action_topic, c_action_msg_type
                FROM t_shebeiliebiao2
            WHERE isDeleted=0 AND  shebeiliebiao2Id = :deviceId;
        """)
        device = db.session.execute(sql_device_config, 
                             {"deviceId": id}).first()
        if device is None:
            return None
        config['robot_type'] = device[0]
        config['sampling_freq'] = device[1]
        config['min_episode_length'] = device[2]
        config['image_width'] = device[3]
        config['image_height'] = device[4]
        
        # 状态配置
        config['state_topic'] = device[5]
        config['state_msg_type'] = device[6]
        config['state_msg_fields'] = []
        sql_state_fields = text("""
            SELECT t.c_field 
                FROM t_shebeiliebiao2  j inner join t_state_msg_fields t 
                ON j.shebeiliebiao2Id=t.mdShebeiliebiao2Id
            WHERE j.isDeleted=0 AND t.isDeleted=0 AND  j.shebeiliebiao2Id = :deviceId;
        """)
        state_fields = db.session.execute(sql_state_fields, 
                             {"deviceId": id}).fetchall()
        if state_fields:
            for field, in state_fields:
                config['state_msg_fields'].append(field)
        
        # 行为配置
        config['action_topic'] = device[7]
        config['action_msg_type'] = device[8]
        config['action_msg_fields'] = []
        sql_action_fields = text("""
            SELECT t.c_field 
                FROM t_shebeiliebiao2  j inner join t_action_msg_fields t 
                ON j.shebeiliebiao2Id=t.mdShebeiliebiao2Id
            WHERE j.isDeleted=0 AND t.isDeleted=0 AND  j.shebeiliebiao2Id = :deviceId;
        """)
        action_fields = db.session.execute(sql_action_fields, 
                             {"deviceId": id}).fetchall()
        if action_fields:
            for field, in action_fields:
                config['action_msg_fields'].append(field)
        
        # 摄像头配置
        config['cameras'] = []
        sql_camera = text("""
            SELECT t.c_name1,t.c_topic 
                FROM t_shebeiliebiao2  j inner join t_jiqirenshexiangtou t 
                ON j.shebeiliebiao2Id=t.mdShebeiliebiao2Id
            WHERE j.isDeleted=0 AND t.isDeleted=0 AND  j.shebeiliebiao2Id = :deviceId;
        """)
        cameras = db.session.execute(sql_camera, 
                             {"deviceId": id}).fetchall()
        if cameras:
            for name, topic in cameras:
                config['cameras'].append({
                    'name': name,
                    'topic': topic
                })
        return config
    
    def update_task_status(self, taskid, status):
        task = db.session.query(DataProcessTask).filter_by(shujuchulirenwuId=taskid, isDeleted=0).first()
        if task:
            task.c_renwuzhuangtai = status
            task.modifiedOn = datetime.now()
            db.session.commit()
    
    def insert_converted_file(self, userid, fileid, filetype, position):
        data = ConvertedFiles()
        guid = uuid.uuid4().hex
        data.zhuanhuanliebiaoId = f"0001016-{guid}"
        data.createdOn = datetime.now()
        data.createdBy = userid
        data.modifiedOn = datetime.now()
        data.modifiedBy = userid
        data.mdDatalistId = fileid
        data.c_mubiaogeshi = filetype
        data.c_wenjianweizhi = position

        result = db.session.add(data)
        db.session.commit()

    
    
    
    
    