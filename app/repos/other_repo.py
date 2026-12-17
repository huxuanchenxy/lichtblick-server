import os
import time
from datetime import datetime
import json
import uuid

from app.models.base import Base
from app.models import Options, Skill, DataProcessTask, ConvertedFiles, Device
from sqlalchemy import text
from app.extensions import db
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
    
    def get_Steps(self):
        sql_state_fields = text("""
              SELECT caijibuzhouId, c_caozuowuti, c_caozuomubiao, c_buzhoumiaoshu, c_suoshudongzuoji  FROM t_caijibuzhou where isDeleted = 0;	           
        """) 
        data = db.session.execute(sql_state_fields).fetchall()
        # breakpoint()         
        return data
    
    def get_project_file(self, fileid):
        sql_state_fields = text("""
              select  a.c_suoshurenwu , b.c_suoshuxiangmu, c.c_xiangmumingcheng
                FROM t_datalist a
                LEFT JOIN t_caijirenwu b on a.c_suoshurenwu = b.caijirenwuId
                JOIN t_xiangmuliebiao c on b.c_suoshuxiangmu = c.xiangmuliebiaoId
                WHERE datalistId = :fileid           
        """) 
        data = db.session.execute(sql_state_fields, {"fileid": fileid}).fetchone()
        return data

    def  get_DataListfById(self, datalistId):
        sql_state_fields = text("""
              SELECT c_fileLocationMinio,c_suoshurenwu,c_dangqianzhuangtai FROM 
              t_datalist    WHERE    datalistId=:datalistId AND isDeleted=0;	           
        """) 
        row = db.session.execute(sql_state_fields, {"datalistId": datalistId}).fetchone()
        # breakpoint()         
        return row
    
    
    def  get_LogById(self, shujuid):
        sql_state_fields = text("""
              SELECT c_rizhineirong FROM t_rizhi WHERE c_shujuid=:shujuid  ORDER BY CreatedOn DESC LIMIT 1  ;	           
        """) 
        row = db.session.execute(sql_state_fields, {"shujuid": shujuid}).fetchone()
        # breakpoint()         
        return row
      
    def insert_task(self, task_list):        
        formatted_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        placeholders = []
        all_params = []
        for task in task_list:
            guid = str(uuid.uuid4()).replace("-", "")
            id_val = f"0001017-{guid}"
            placeholders.append("(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)")
            all_params.extend([
                id_val,
                formatted_date,
                task["userid"],
                task["userid"],
                task["depid"],
                formatted_date,
                task["userid"],
                0,
                task["tasktype"],
                1,
                task["fileid"]
            ])

        insert_sql = f"""
            INSERT INTO t_shujuchulirenwu 
            (shujuchulirenwuId, createdOn, createdBy, ownerUser, ownerDepartment, 
            modifiedOn, modifiedBy, isDeleted, c_renwuleixing, c_renwuzhuangtai, c_wenjianid)
            VALUES {",".join(placeholders)}
        """
        conn =  db.session.connection().connection  # 获取原生连接对象
        try:
            with conn.cursor() as cur:
                cur.execute(insert_sql, all_params)
                # print("插入成功");
            conn.commit()                
        except Exception as e:
            conn.rollback()               
        finally:
            conn.close()
        
    
    def get_Steps_by_taskId(self, taskId):
        sql_state_fields = text("""
            select b.c_caijidongzuo, d.caijibuzhouId, d.c_buzhoumiaoshu from t_caijirenwu a
	            JOIN t_caijidongzuo b on a.c_caijidongzuo = b.caijidongzuoId
                JOIN t_reference_list_map c on a.c_caijidongzuo = c.objectId
                JOIN t_caijibuzhou d on c.toId = d.caijibuzhouId
	            WHERE caijirenwuId = :taskId;
        """)
        data = db.session.execute(sql_state_fields, 
                             {"taskId": taskId}).fetchall()
        return data
    
    def get_Steps_by_taskAction(self, taskAction):
        sql_state_fields = text("""
            select a.c_caijidongzuo, c.caijibuzhouId, c.c_buzhoumiaoshu from t_caijidongzuo a
                JOIN t_reference_list_map b on b.objectId = a.caijidongzuoId
                JOIN t_caijibuzhou c on c.caijibuzhouId = b.toId
                where caijidongzuoId = :taskAction
        """)
        data = db.session.execute(sql_state_fields, 
                             {"taskAction": taskAction}).fetchall()
        return data
    
    def get_task_of_episode(self, fileId):
        sql_state_fields = text("""
            SELECT a.c_suoshurenwu, a.c_suoshushebei, c.caijidongzuoId, c.c_caijidongzuo
                FROM t_datalist a 
                JOIN t_caijirenwu b on b.caijirenwuId = a.c_suoshurenwu
                JOIN t_caijidongzuo c on c.caijidongzuoId = b.c_caijidongzuo
                WHERE a.datalistId = :fileId;
        """)
        data = db.session.execute(sql_state_fields, 
                             {"fileId": fileId}).first()
        return data
    
    def get_device_config(self, id):
        config = {
        }
        
        # 基本信息
        # device = db.session.query(Device).filter_by(isDeleted = 0, shebeiliebiaoId=id).first()
        sql_device_config = text("""
            SELECT c_shebeimingcheng, c_sampling_freq, c_image_width, c_image_height
                FROM t_shebeiliebiao2
            WHERE isDeleted=0 AND  shebeiliebiao2Id = :deviceId;
        """)
        device = db.session.execute(sql_device_config, 
                             {"deviceId": id}).first()
        if device is None:
            return None
        config['robot_type'] = device[0]
        config['sampling_freq'] = device[1]
        config['image_width'] = device[2]
        config['image_height'] = device[3]
        
        # 状态配置
        config['state_topic'] = []
        # 存储的是状态主题的名称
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
                config['state_topic'].append({
                    'name': field
                })
        
        # 行为配置
        config['action_topic'] = []
        # 存储的是行为主题的名称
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
                config['action_topic'].append({
                    'name': field
                })
        
        # # 摄像头配置
        # config['cameras'] = []
        # sql_camera = text("""
        #     SELECT t.c_name1,t.c_topic 
        #         FROM t_shebeiliebiao2  j inner join t_jiqirenshexiangtou t 
        #         ON j.shebeiliebiao2Id=t.mdShebeiliebiao2Id
        #     WHERE j.isDeleted=0 AND t.isDeleted=0 AND  j.shebeiliebiao2Id = :deviceId;
        # """)
        # cameras = db.session.execute(sql_camera, 
        #                      {"deviceId": id}).fetchall()
        # if cameras:
        #     for name, topic in cameras:
        #         config['cameras'].append({
        #             'name': name,
        #             'topic': topic
        #         })
        return config
    
    def get_tasks_pending(self):
        # sql = text("""
        #     SELECT a.shujuchulirenwuId, a.c_wenjianid, b.c_fileLocationMinio, a.c_renwuleixing, a.c_renwuzhuangtai, c.c_jiqirenshebei
        #     FROM t_shujuchulirenwu a 
        #         join t_datalist b on a.c_wenjianid = b.datalistId 
        #         join t_caijirenwu c on a.c_wenjianid = c.c_caijishuju
        #     WHERE a.c_renwuzhuangtai = 1 and a.isDeleted = 0 order by a.createdOn
        # """)
        sql = text("""
            WITH ranked_data AS (
                SELECT a.shujuchulirenwuId, 
                    a.c_wenjianid, 
                    b.c_fileLocationMinio, 
                    a.c_renwuleixing, 
                    a.c_renwuzhuangtai, 
                    c.mdCaijirenwuId,
                    a.createdOn,
                    d.c_jiqirenshebei,
                    ROW_NUMBER() OVER (PARTITION BY a.shujuchulirenwuId ORDER BY a.createdOn DESC) AS rn
                FROM t_shujuchulirenwu a 
                JOIN t_datalist b ON a.c_wenjianid = b.datalistId 
                JOIN t_renwuguanlicongbiao c ON c.c_caijishuju = a.c_wenjianid
                JOIN t_caijirenwu d on d.caijirenwuId = c.mdCaijirenwuId
                WHERE a.c_renwuzhuangtai = 1 
                AND a.isDeleted = 0
            )
            SELECT shujuchulirenwuId, 
                c_wenjianid, 
                c_fileLocationMinio, 
                c_renwuleixing, 
                c_renwuzhuangtai, 
                c_jiqirenshebei
            FROM ranked_data
            WHERE rn = 1
            ORDER BY createdOn;
        """)

        list = db.session.execute(sql).fetchall()
        return list
    
    def get_tasks_running(self):
        list = db.session.query(DataProcessTask).filter_by(c_renwuzhuangtai=2, isDeleted=0).all()
        return list
    
    def get_convert_task_by_status(self, status):
        sql = text("""
            select shujuchulirenwuId, c_renwuleixing, c_wenjianid 
                from t_shujuchulirenwu 
                where isDeleted = 0 and c_renwuzhuangtai = :status
        """)
        
        list = db.session.execute(sql, {"status": status}).fetchall()
        return list
    
    def get_convert_file_by_fileId(self, fileId):
        sql = text("""
            select c_fileLocationMinio, c_suoshushebei from t_datalist where datalistId = :fileId
        """)
        
        file = db.session.execute(sql, {"fileId": fileId}).fetchone()
        return file
    
    def get_deviceId_by_fileId(self, fileId):
        sql = text("""
            SELECT 
                b.c_jiqirenshebei,
                b.caijirenwuId,
                b.c_renwumingcheng
            FROM t_renwuguanlicongbiao a
            JOIN t_caijirenwu b 
                ON b.caijirenwuId = a.mdCaijirenwuId
            WHERE 
                a.c_caijishuju = :fileId
                AND a.isDeleted = 0
            ORDER BY 
                b.createdOn DESC
        """)
        
        list = db.session.execute(sql, {"fileId": fileId}).fetchall()
        return list
    
    def get_merge_files_by_id(self, taskId):
        sql = text("""
            SELECT a.c_shujuhebingrenwumingcheng, c.c_wenjianid from t_shujuhebingrenwu a
                JOIN t_reference_list_map b on a.shujuhebingrenwuId = b.objectId
                JOIN t_shujuchulirenwu c on c.shujuchulirenwuId = b.toId
                WHERE a.shujuhebingrenwuId = :taskId
        """)
        
        list = db.session.execute(sql, {"taskId": taskId}).fetchall()
        return list
    
    def get_merge_task_by_status(self, status):
        sql = text("""
            SELECT shujuhebingrenwuId from t_shujuhebingrenwu WHERE isDeleted = 0 AND c_renwuzhuangtai = :status
        """)
        
        list = db.session.execute(sql, {"status": status}).fetchall()
        return list
    
    def get_converted_by_fileIds(self, fileIds, convert_type):
        sql = text("""
            WITH ranked_data AS (
                SELECT *,
                    ROW_NUMBER() OVER (PARTITION BY mdDatalistId ORDER BY modifiedOn DESC) AS rn
                FROM t_zhuanhuanliebiao
                WHERE c_mubiaogeshi = :convert_type AND isDeleted=0 AND mdDatalistId IN :fileIds
            )
            SELECT mdDatalistId, c_wenjianweizhi, createdOn
            FROM ranked_data
            WHERE rn = 1;
        """)
        list = db.session.execute(sql, {"fileIds": tuple(fileIds), "convert_type": convert_type}).fetchall()
        return list
    
    def get_quality_task_by_status(self, status):
        sql = text("""
            SELECT datalistId, c_fileLocationMinio FROM t_datalist 
            WHERE isDeleted != 1 AND c_qingxizhuangtai = :status;
        """)
        
        list = db.session.execute(sql, {"status": status}).fetchall()
        return list

    def update_task_status(self, taskid, status):
        task = db.session.query(DataProcessTask).filter_by(shujuchulirenwuId=taskid, isDeleted=0).first()
        if task:
            task.c_renwuzhuangtai = status
            task.modifiedOn = datetime.now()
            db.session.commit()
    
    def update_merge_task_status(self, taskId, data):
        set_clause = ", ".join([f"{key} = :{key}" for key in data.keys()])
        sql = text(f"""
            UPDATE t_shujuhebingrenwu 
            SET {set_clause}
            WHERE shujuhebingrenwuId = :taskId
        """)
        params = {**data, "taskId": taskId}
        db.session.execute(sql, params)
        db.session.commit()
    
    def update_quality_task_status(self, fileId, status):
        sql = text(f"""
            UPDATE t_datalist 
            SET c_qingxizhuangtai = :status
            WHERE datalistId = :fileId
        """)
        params = {"fileId": fileId, "status": status}
        db.session.execute(sql, params)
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
        data.isDeleted = 0

        result = db.session.add(data)
        db.session.commit()


    def insert_log(self, id, content):
        """
        id: 可以是数据列表的id或者是转换task的id
        """

        sql = text(f"""
            INSERT INTO t_rizhi (rizhiId, createdOn, createdBy, ownerUser, ownerDepartment, isDeleted, c_shujuid, c_rizhineirong) 
                VALUES (:rizhiId, :createdOn, :createdBy, :ownerUser, :ownerDepartment, :isDeleted, :c_shujuid, :c_rizhineirong)
        """)
        guid = uuid.uuid4().hex
        params = {
            "rizhiId": f"0000000-{guid}",
            "createdOn": datetime.now(),
            "createdBy": "script",
            "ownerUser": "script",
            "ownerDepartment": "script",
            "isDeleted": 0,
            "c_shujuid": id,
            "c_rizhineirong": content
        }
        db.session.execute(sql, params)
        db.session.commit()
    
    
    
    