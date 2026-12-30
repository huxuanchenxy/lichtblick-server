"""标注版本接口（url_prefix=/annotation_version）。

同一个数据（fileid）可以有多份标注，用 version 区分（用户自建字符串，URL 传入）。
version 缺省为 default；读取时版本不存在会自动创建。

遵循项目现有约定：
  - 响应统一 {code, data, message}，code=0 成功；
  - 通过 @parse_params 合并 GET/POST 参数到 request.params；
  - 同一版本原地覆盖保存，不保留修订历史。

乐观锁：
  保存必须带上读取时拿到的 revision，服务端按 revision 条件更新，
  不匹配返回 code=409，不允许强制覆盖。

接口：
  GET/POST /annotation_version/get       参数 fileid[, version][, username] -> {version, revision, annotations, ...}
  GET/POST /annotation_version/save      参数 fileid, version, revision, annotations[, username]
"""

import json

from flask import Blueprint, request

from app.models import DEFAULT_VERSION
from app.repos import AnnonationVersionRepo
from app.utils.utils import parse_params

bp = Blueprint('annotation_version', __name__, url_prefix='/annotation_version')

repo = AnnonationVersionRepo()

# 单版本内容上限，防止异常 payload 撑爆行/包
MAX_CONTENT_BYTES = 1024 * 1024


def _fail(message, code=1, data=None):
    return {"code": code, "data": data, "message": message}


def _param(name, default=''):
    value = request.params.get(name, default)
    return value if value is not None else default


def _version_of(params):
    return (_param('version') or DEFAULT_VERSION).strip() or DEFAULT_VERSION


def _parse_content(row):
    try:
        content = json.loads(row.content or '{}')
    except (TypeError, ValueError):
        content = {}
    annotations = content.get('annotations') if isinstance(content, dict) else None
    return annotations if isinstance(annotations, list) else []


def _format_datetime(value):
    if not value:
        return ''
    try:
        return value.strftime('%Y-%m-%d %H:%M:%S')
    except (AttributeError, TypeError):
        return str(value)


def version_to_dict(row):
    if row is None:
        return None
    return {
        "version": row.version,
        "revision": row.revision,
        "annotations": _parse_content(row),
        "createdBy": row.createdBy or '',
        "createdOn": _format_datetime(row.createdOn),
        "modifiedBy": row.modifiedBy or '',
        "modifiedOn": _format_datetime(row.modifiedOn),
    }


def _parse_annotations(raw):
    """接受数组或 JSON 字符串，返回 (annotations, error)。"""
    if raw is None or raw == '':
        return [], None
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return None, "annotations 不是合法的 JSON"
    if not isinstance(raw, list):
        return None, "annotations 必须是数组"
    return raw, None


@bp.route('/get', methods=['GET', 'POST'])
@parse_params
def get():
    fileid = (_param('fileid') or '').strip()
    if not fileid:
        return _fail("缺少 fileid")
    version = _version_of(request.params)
    username = (_param('username') or '').strip()
    try:
        row = repo.get_or_create(fileid, version, user_id=username)
        return {"code": 0, "data": version_to_dict(row), "message": ""}
    except Exception as e:
        return _fail(str(e))


@bp.route('/save', methods=['POST'])
@parse_params
def save():
    fileid = (_param('fileid') or '').strip()
    if not fileid:
        return _fail("缺少 fileid")
    version = _version_of(request.params)
    username = (_param('username') or '').strip()

    revision = _param('revision', None)
    if revision is None or revision == '':
        return _fail("缺少 revision")
    try:
        revision = int(revision)
    except (TypeError, ValueError):
        return _fail("revision 必须是整数")

    annotations, err = _parse_annotations(request.params.get('annotations'))
    if err:
        return _fail(err)

    content = {"annotations": annotations}
    body = json.dumps(content, ensure_ascii=False)
    if len(body.encode('utf-8')) > MAX_CONTENT_BYTES:
        return _fail("标注内容过大")

    try:
        rowcount, row = repo.save(fileid, version, revision, content, user_id=username)
        if row is None:
            return _fail(f"版本不存在：{version}", code=1)
        if rowcount == 0:
            return _fail(
                f"版本已被他人修改（当前 revision={row.revision}），请刷新后重试",
                code=409,
                data=version_to_dict(row),
            )
        return {"code": 0, "data": version_to_dict(row), "message": ""}
    except Exception as e:
        return _fail(str(e))
