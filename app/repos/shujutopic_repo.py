# -*- coding: utf-8 -*-
"""t_shujutopic（数据 topic 明细）写入。"""
import uuid
from datetime import datetime

from sqlalchemy import text

from app.extensions import db

ENTITY_PREFIX = "0001019"


class ShujutopicRepo:
    """按 mdDatalistId 维护 t_shujutopic 记录。"""

    def replace_topics(self, datalist_id, topics, created_by=""):
        """重建某条数据的 topic 明细：先软删旧行，再插入新行，返回插入行数。

        topics 为 info_job.probe_mcap 返回的 topics 列表（topic / messageCount / durationSec）；
        c_topicmingcheng=topic、c_zhenshu=消息数、c_shichang=时长（int 秒，四舍五入）。
        """
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        created_by = (created_by or "")[:40]
        try:
            db.session.execute(text("""
                UPDATE `lowcode_copy`.`t_shujutopic`
                SET isDeleted = 1, modifiedOn = :now
                WHERE mdDatalistId = :datalistId AND isDeleted = 0
            """), {"datalistId": datalist_id, "now": now})

            rows = [{
                "shujutopicId": f"{ENTITY_PREFIX}-{uuid.uuid4().hex}",
                "createdOn": now,
                "createdBy": created_by,
                "modifiedOn": now,
                "modifiedBy": created_by,
                "isDeleted": 0,
                "mdDatalistId": datalist_id,
                "c_shichang": int(round(float(item.get("durationSec") or 0))),
                "c_zhenshu": int(item.get("messageCount") or 0),
                "c_topicmingcheng": (item.get("topic") or "")[:200],
            } for item in (topics or [])]

            if rows:
                db.session.execute(text("""
                    INSERT INTO `lowcode_copy`.`t_shujutopic`
                        (shujutopicId, createdOn, createdBy, modifiedOn, modifiedBy, isDeleted,
                         mdDatalistId, c_shichang, c_zhenshu, c_topicmingcheng)
                    VALUES
                        (:shujutopicId, :createdOn, :createdBy, :modifiedOn, :modifiedBy, :isDeleted,
                         :mdDatalistId, :c_shichang, :c_zhenshu, :c_topicmingcheng)
                """), rows)
            db.session.commit()
            return len(rows)
        except Exception:
            db.session.rollback()
            raise
