# -*- coding: utf-8 -*-
"""把「采集人员表」从表人员同步写回主表「采集员1」（保存事件驱动，非定时全量轮询）。

触发链路：
  明道云页面点保存 -> t_caijirenyuanbiao 增删改（MySQL 触发器写入事件表）
      -> 后端 1 秒级消费事件表 -> sync_one(parentId)
      -> 汇总从表有效行 -> t_xiangmuchengyuan.c_chengyuan -> t_user.userId
      -> 调用明道云 crud/saveRecord 写主表 caijiyuan1

为什么走明道云 Web 保存接口（crud/saveRecord）而不是直接写 t_reference_list_map：
  - 直接改中间表不会被明道云应用层的引用字段缓存/表单状态感知，详情页刷新仍显示空；
  - 调用平台自己的保存接口等价于用户在页面点击保存，平台会同步中间表映射、
    修订历史 t_revision_history 以及页面缓存，显示与数据一致。

仅在汇总结果与主表当前 caijiyuan1 不一致时才调用保存接口，避免无谓触发审批/流程。
"""
from __future__ import annotations

import base64
import json
import logging
import os
import threading
import time
import urllib.parse

import requests
from sqlalchemy import text

from app.extensions import db

logger = logging.getLogger(__name__)

LOWCODE_BASE = os.environ.get('LOWCODE_BASE_URL', 'http://10.89.33.94:8686')
ADMIN_USER = os.environ.get('LOWCODE_ADMIN_USER', 'admin')
ADMIN_PASSWORD = os.environ.get('LOWCODE_ADMIN_PASSWORD', 'admin')
EVENT_POLL_INTERVAL = float(os.environ.get('CAIJIYUAN1_POLL_INTERVAL', '1'))
# 写回后的冷却时间：避免平台未接受写回时陷入「写回 -> 重写从表 -> 新事件 -> 再写回」的自激循环
WRITE_COOLDOWN = float(os.environ.get('CAIJIYUAN1_WRITE_COOLDOWN', '30'))
ENTITY_NAME = 'CaijirenwuNew'
EVENT_TABLE = 't_caijiyuan1_sync_event'

_lock = threading.Lock()
_session_cache: dict = {'session': None, 'expires_at': 0.0}
_cooldown_until: dict[str, float] = {}


def _encrypt_password(password: str):
    try:
        from Crypto.Cipher import PKCS1_v1_5
        from Crypto.PublicKey import RSA
    except ImportError as exc:
        raise RuntimeError('缺少 pycryptodome，无法登录明道云进行同步') from exc
    key = requests.get(f'{LOWCODE_BASE}/user/getPublicKey', timeout=8).json()
    if key.get('code') != 200:
        raise RuntimeError(f"获取明道云公钥失败: {key.get('message')}")
    data = key['data']
    pem = '-----BEGIN PUBLIC KEY-----\n' + data['publicKey'] + '\n-----END PUBLIC KEY-----'
    cipher = PKCS1_v1_5.new(RSA.import_key(pem))
    raw = json.dumps({'password': password, 'loginToken': data['loginToken']}).encode('utf-8')
    return base64.b64encode(cipher.encrypt(raw)).decode('ascii'), data['loginToken']


def _login() -> requests.Session:
    """按明道云前端登录流程获取会话（RSA 加密密码 + loginToken）。"""
    enc, login_token = _encrypt_password(ADMIN_PASSWORD)
    s = requests.Session()
    resp = s.post(
        f'{LOWCODE_BASE}/user/login',
        json={'user': ADMIN_USER, 'password': enc, 'imgCode': None},
        timeout=10,
    )
    payload = resp.json()
    if payload.get('code') != 200:
        raise RuntimeError(f"明道云登录失败: {payload.get('message')}")
    info = payload['data']
    s.cookies.set('TOKEN', login_token)
    s.cookies.set('uid', urllib.parse.quote(json.dumps(info, ensure_ascii=False)))
    return s


def _get_session() -> requests.Session:
    now = time.time()
    sess = _session_cache.get('session')
    if sess is not None and now < _session_cache.get('expires_at', 0):
        return sess
    sess = _login()
    _session_cache['session'] = sess
    # 30 分钟刷新一次会话，避免长时间运行后令牌失效
    _session_cache['expires_at'] = now + 1800
    return sess


def _reset_session() -> None:
    _session_cache['session'] = None
    _session_cache['expires_at'] = 0.0


def _expect_users_by_parent(parent_id: str | None = None) -> dict[str, list[dict]]:
    """从从表 -> 项目成员 -> 用户，得到每个采集任务应有的 User 列表。"""
    sql = """
        SELECT b.mdCaijirenwuNewId AS parent_id, u.userId, u.userName
          FROM t_caijirenyuanbiao b
          JOIN t_xiangmuchengyuan m ON m.xiangmuchengyuanId = b.c_caijirenyuan
          JOIN t_user u ON u.userId = m.c_chengyuan
         WHERE IFNULL(b.isDeleted, 0) = 0
           AND b.mdCaijirenwuNewId IS NOT NULL
           AND b.c_caijirenyuan IS NOT NULL
           AND b.c_caijirenyuan <> ''
    """
    params = {}
    if parent_id:
        sql += ' AND b.mdCaijirenwuNewId = :pid'
        params['pid'] = parent_id
    sql += ' GROUP BY b.mdCaijirenwuNewId, u.userId, u.userName ORDER BY b.mdCaijirenwuNewId, u.userName'
    rows = db.session.execute(text(sql), params).fetchall()
    result: dict[str, list[dict]] = {}
    for pid, user_id, user_name in rows:
        result.setdefault(pid, []).append({'id': user_id, 'name': user_name})
    return result


def _active_parents() -> list[str]:
    rows = db.session.execute(text("""
        SELECT caijirenwuNewId FROM t_caijirenwunew WHERE IFNULL(isDeleted, 0) = 0
    """)).fetchall()
    return [r[0] for r in rows]


def _current_ids(value) -> set[str]:
    """formData.caijiyuan1 可能是 [{id,name}] 也可能是 [id]。"""
    if not value or not isinstance(value, list):
        return set()
    ids = set()
    for item in value:
        uid = item.get('id') if isinstance(item, dict) else item
        if uid:
            ids.add(str(uid))
    return ids


def _sync_parent(sess: requests.Session, pid: str, want: list[dict]) -> bool:
    """同步单条采集任务；仅当页面值与期望不一致时调用平台保存接口。返回是否发生写回。"""
    q = sess.get(
        f'{LOWCODE_BASE}/crud/formUpdateQuery',
        params={'entity': ENTITY_NAME, 'id': pid},
        timeout=10,
    ).json()
    if q.get('code') != 200:
        raise RuntimeError(f"读取表单失败: {q.get('message')}")
    form_data = (q.get('data') or {}).get('formData') or {}
    if _current_ids(form_data.get('caijiyuan1')) == {u['id'] for u in want}:
        return False
    form_data['caijiyuan1'] = want
    # 明道云对主表/从表「采集数量」有非空校验；历史数据可能存在 NULL，
    # 提交完整 formData 时补 0，避免保存被校验拦截。
    if form_data.get('caijishuliang') is None:
        form_data['caijishuliang'] = 0
    children = form_data.get('Caijirenyuanbiao')
    if isinstance(children, list):
        for child in children:
            if isinstance(child, dict) and child.get('caijishuliang') is None:
                child['caijishuliang'] = 0
    r = sess.post(
        f'{LOWCODE_BASE}/crud/saveRecord',
        params={'entity': ENTITY_NAME, 'id': pid},
        json=form_data,
        timeout=15,
    ).json()
    if r.get('code') != 200:
        raise RuntimeError(f"保存表单失败: {r.get('error') or r.get('message')}")
    logger.info(f"[caijiyuan1同步] {pid} -> {[u['name'] for u in want]}")
    return True


def sync_one(parent_id: str) -> dict:
    """保存事件驱动：只同步一条采集任务的「采集员1」。"""
    parent_id = str(parent_id or '').strip()
    if not parent_id:
        return {'checked': 0, 'updated': 0, 'skipped': True, 'errors': []}
    if time.time() < _cooldown_until.get(parent_id, 0):
        return {'checked': 0, 'updated': 0, 'skipped': True, 'errors': []}
    if not _lock.acquire(blocking=False):
        return {'checked': 0, 'updated': 0, 'skipped': True, 'errors': []}
    try:
        expected = _expect_users_by_parent(parent_id)
        want = expected.get(parent_id, [])
        sess = _get_session()
        try:
            updated = _sync_parent(sess, parent_id, want)
            if updated:
                _cooldown_until[parent_id] = time.time() + WRITE_COOLDOWN
            return {'checked': 1, 'updated': int(updated), 'skipped': False, 'errors': []}
        except Exception as exc:
            _reset_session()
            msg = f'{parent_id}: {exc}'
            logger.warning(f'[caijiyuan1同步] {msg}')
            return {'checked': 1, 'updated': 0, 'skipped': False, 'errors': [msg]}
    except Exception as exc:
        logger.exception('[caijiyuan1同步] 单条同步异常')
        return {'checked': 0, 'updated': 0, 'skipped': False, 'errors': [str(exc)]}
    finally:
        _lock.release()


def sync_all() -> dict:
    """手动全量同步所有有效采集任务（供接口按需触发，不参与定时调度）。"""
    if not _lock.acquire(blocking=False):
        return {'checked': 0, 'updated': 0, 'skipped': True, 'errors': []}
    try:
        parents = _active_parents()
        expected = _expect_users_by_parent()
        sess = _get_session()
        updated = 0
        errors: list[str] = []
        for pid in parents:
            try:
                updated += int(_sync_parent(sess, pid, expected.get(pid, [])))
            except Exception as exc:
                errors.append(f'{pid}: {exc}')
                logger.warning(f"[caijiyuan1同步] {pid} 失败: {exc}")
                _reset_session()
        return {'checked': len(parents), 'updated': updated, 'skipped': False, 'errors': errors}
    except Exception as exc:
        logger.exception('[caijiyuan1同步] 全量同步异常')
        return {'checked': 0, 'updated': 0, 'skipped': False, 'errors': [str(exc)]}
    finally:
        _lock.release()


def consume_events(app) -> int:
    """消费从表保存事件队列，按 parentId 去重后逐条同步。返回处理的事件数。"""
    with app.app_context():
        max_id = db.session.execute(text(f'SELECT MAX(autoId) FROM `{EVENT_TABLE}`')).scalar()
        if max_id is None:
            return 0
        rows = db.session.execute(text(
            f'SELECT parentId FROM `{EVENT_TABLE}` WHERE autoId <= :m '
            'GROUP BY parentId ORDER BY MIN(autoId)'
        ), {'m': max_id}).fetchall()
        pids = [r[0] for r in rows if r[0]]
        db.session.execute(text(f'DELETE FROM `{EVENT_TABLE}` WHERE autoId <= :m'), {'m': max_id})
        db.session.commit()
        for pid in pids:
            sync_one(pid)
    return len(pids)


def start_sync_listener(app) -> None:
    """启动守护线程：监听从表保存事件队列，仅在点保存产生事件时同步。"""
    def _run():
        logger.info(f'[caijiyuan1同步] 保存事件监听已启动，轮询间隔 {EVENT_POLL_INTERVAL} 秒')
        while True:
            try:
                consume_events(app)
            except Exception:
                logger.exception('[caijiyuan1同步] 消费事件异常')
                try:
                    db.session.rollback()
                except Exception:
                    pass
            time.sleep(EVENT_POLL_INTERVAL)

    threading.Thread(target=_run, daemon=True, name='caijiyuan1-sync').start()
