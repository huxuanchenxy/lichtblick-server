import logging
import os
import time
from datetime import datetime
import json
import uuid

from app.models.base import Base
from app.models import Options, Skill, DataProcessTask, ConvertedFiles, Device
from sqlalchemy import text
from app.extensions import db

logger = logging.getLogger(__name__)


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

    def get_log_by_job_id(self, job_id):
        """按任务 id 取日志（精确命中，不会和同数据的其它任务串台）。

        没有 c_jobId 列（DDL 未执行）时返回 None，不抛异常。
        """
        sql = text("""
            SELECT c_rizhineirong FROM t_rizhi
            WHERE c_jobId = :jobId
            ORDER BY CreatedOn DESC
            LIMIT 1
        """)
        try:
            return db.session.execute(sql, {"jobId": job_id}).fetchone()
        except Exception as e:
            db.session.rollback()
            if "Unknown column" in str(e):
                return None
            raise

    def list_logs_by_datalist_id(self, shujuid):
        """某个数据的全部日志（按时间倒序），带 jobId，便于前端列出多份。

        没有 c_jobId 列时该列返回 NULL。
        """
        sql = text("""
            SELECT c_jobId, CreatedOn, c_rizhineirong FROM t_rizhi
            WHERE c_shujuid = :shujuid
            ORDER BY CreatedOn DESC
        """)
        sql_legacy = text("""
            SELECT NULL AS c_jobId, CreatedOn, c_rizhineirong FROM t_rizhi
            WHERE c_shujuid = :shujuid
            ORDER BY CreatedOn DESC
        """)
        try:
            return db.session.execute(sql, {"shujuid": shujuid}).fetchall()
        except Exception as e:
            db.session.rollback()
            if "Unknown column" not in str(e):
                raise
            return db.session.execute(sql_legacy, {"shujuid": shujuid}).fetchall()
      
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


    def insert_log(self, id, content, jobId=None):
        """
        id: 可以是数据列表的id或者是转换task的id
        jobId: 任务 id（t_shujujob.jobId）。新调度器传，老流程（质检/旧转换）不传，
               写 NULL。按任务查日志靠它精确命中，不和数据 id 混用。

        t_rizhi.c_jobId 是新增列（scripts/alter_rizhi_add_jobid.sql）。
        如果开发库还没执行那段 DDL，这里自动退回不带 jobId 的写法，
        保证日志不会因为改表没跟上而整条丢失。
        """

        params = {
            "rizhiId": f"0000000-{uuid.uuid4().hex}",
            "createdOn": datetime.now(),
            "createdBy": "script",
            "ownerUser": "script",
            "ownerDepartment": "script",
            "isDeleted": 0,
            "c_shujuid": id,
            "c_rizhineirong": content
        }

        sql_with_job = text("""
            INSERT INTO t_rizhi (rizhiId, createdOn, createdBy, ownerUser, ownerDepartment, isDeleted, c_shujuid, c_jobId, c_rizhineirong) 
                VALUES (:rizhiId, :createdOn, :createdBy, :ownerUser, :ownerDepartment, :isDeleted, :c_shujuid, :c_jobId, :c_rizhineirong)
        """)
        sql_without_job = text("""
            INSERT INTO t_rizhi (rizhiId, createdOn, createdBy, ownerUser, ownerDepartment, isDeleted, c_shujuid, c_rizhineirong) 
                VALUES (:rizhiId, :createdOn, :createdBy, :ownerUser, :ownerDepartment, :isDeleted, :c_shujuid, :c_rizhineirong)
        """)

        if jobId:
            # 先按「带 jobId」写。表还没加列时 MySQL 报 Unknown column，
            # 再退回老写法，保证日志不会丢。
            # 不用 _has_jobid_column() 预判：那个查询在并发下可能返回错误值，
            # 会把本该带 jobId 的日志写成 NULL（曾经真实发生过）。
            params["c_jobId"] = jobId
            try:
                db.session.execute(sql_with_job, params)
                db.session.commit()
                return
            except Exception as e:
                db.session.rollback()
                if "Unknown column" not in str(e):
                    raise
                # 表确实没有 c_jobId 列：退回老写法，但要留下痕迹，
                # 否则「日志写进去了但按任务查不到」会变成静默故障。
                logger.warning(f"t_rizhi 没有 c_jobId 列，日志 {id} 将不带 jobId 写入"
                               f"（原 jobId={jobId}）")
                params.pop("c_jobId", None)
                # 日志 id 每次重写，避免失败那次已经消耗掉但事务回滚
                params["rizhiId"] = f"0000000-{uuid.uuid4().hex}"
        db.session.execute(sql_without_job, params)
        db.session.commit()

    def _has_jobid_column(self):
        """t_rizhi 是否已有 c_jobId 列。仅用于排查/一次性脚本，业务路径不依赖它
        （insert_log / 查询都改成「先试带 jobId 的 SQL，Unknown column 再退回」，
        避免预检查在并发下返回错误值）。"""
        cols = db.session.execute(text("SHOW COLUMNS FROM t_rizhi")).fetchall()
        return any(str(c[0]).lower() == "c_jobid" for c in cols)
    
    
    
    