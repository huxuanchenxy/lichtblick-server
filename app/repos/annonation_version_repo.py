import json
import uuid
from datetime import datetime

from app.extensions import db
from app.models import AnnonationVersion

# 明道云对象编号（t_meta_entity.entityCode）：1041 -> 任务动作new
# 标注版本是自建表，沿用同一套业务 ID 规则：0001xxx + guid
ENTITY_PREFIX = '0001016'
DEFAULT_USER_ID = '0000021-00000000000000000000000000000001'


class AnnonationVersionRepo:
    """标注版本表 t_annonation_version 数据访问层。

    语义：
      - 同一个 fileid 可以有多份标注，按 version（用户自建字符串）区分；
      - 同一版本原地覆盖保存，不保留历史；
      - 乐观锁：保存必须带上读取时的 revision，不匹配则不写入；
      - 删除为逻辑删除（isDeleted=1）。

    表上没有 (c_dataId, c_version) 唯一索引，重复由这里的 get 判断：
    只有确认不存在才 INSERT（create）。
    """

    def get(self, fileid, version):
        return (
            db.session.query(AnnonationVersion)
            .filter(
                AnnonationVersion.fileid == fileid,
                AnnonationVersion.version == version,
                AnnonationVersion.is_deleted == 0,
            )
            .order_by(AnnonationVersion.id.desc())
            .first()
        )

    def create(self, fileid, version, user_id=None, content=None):
        """创建版本；已存在则直接返回已有行，不重复插入。"""
        existing = self.get(fileid, version)
        if existing is not None:
            return existing
        now = datetime.now()
        data = AnnonationVersion(
            annonationVersionId=f"{ENTITY_PREFIX}-{uuid.uuid4().hex}",
            fileid=fileid,
            version=version,
            content=json.dumps(content or {"annotations": []}, ensure_ascii=False),
            revision=0,
            createdBy=user_id or DEFAULT_USER_ID,
            createdOn=now,
            is_deleted=0,
        )
        db.session.add(data)
        db.session.commit()
        return data

    def get_or_create(self, fileid, version, user_id=None):
        data = self.get(fileid, version)
        if data is not None:
            return data
        return self.create(fileid, version, user_id=user_id)

    def save(self, fileid, version, revision, content, user_id=None):
        """按 revision 条件更新，返回 (rowcount, 当前行)。

        rowcount == 0 时调用方需区分「版本不存在」与「revision 冲突」。
        """
        now = datetime.now()
        rowcount = (
            db.session.query(AnnonationVersion)
            .filter(
                AnnonationVersion.fileid == fileid,
                AnnonationVersion.version == version,
                AnnonationVersion.revision == revision,
                AnnonationVersion.is_deleted == 0,
            )
            .update({
                'content': json.dumps(content, ensure_ascii=False),
                'revision': AnnonationVersion.revision + 1,
                'modifiedBy': user_id or DEFAULT_USER_ID,
                'modifiedOn': now,
            })
        )
        db.session.commit()
        return rowcount, self.get(fileid, version)
