"""低代码平台（low-code）用户/登录信息代理接口。

上游低代码平台接口（默认 ``http://10.89.33.94:8686/user/getLoginUser``）不返回
CORS 头，浏览器无法直接跨域调用，所以由本服务同源转发。

鉴权方式与真实浏览器登录一致：把页面 URL 上的 ``sessionId`` 拼成 Cookie 头
``TOKEN=null; uid=%5Bobject%20Object%5D; JSESSIONID=<sessionId>`` 发给上游。

路由：
  GET /pointcloud/login-user?sessionId=xxx

上游地址、Cookie 名、Cookie 模板均可通过环境变量覆盖。
"""

from __future__ import annotations

import json
import os
import urllib.request

from flask import Blueprint, jsonify, request

bp = Blueprint("lowcode", __name__, url_prefix="/pointcloud")

# 低代码平台登录用户接口。
LOGIN_USER_URL = os.environ.get("LOGIN_USER_URL", "http://10.89.33.94:8686/user/getLoginUser")
SESSION_COOKIE_NAME = os.environ.get("SESSION_COOKIE_NAME", "JSESSIONID")
# 浏览器真实登录时携带的其余 Cookie；{name}/{value} 会被替换。
COOKIE_TEMPLATE = "TOKEN=null; uid=%5Bobject%20Object%5D; {name}={value}"


@bp.get("/login-user")
def login_user():
    session_id = request.args.get("sessionId")
    headers: dict[str, str] = {}
    if session_id:
        headers["Cookie"] = COOKIE_TEMPLATE.format(name=SESSION_COOKIE_NAME, value=session_id)

    req = urllib.request.Request(LOGIN_USER_URL, headers=headers) if headers else LOGIN_USER_URL

    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            status = resp.status
    except Exception as exc:  # noqa: BLE001 - 上游异常直接反馈给前端
        return jsonify({"error": f"login user upstream failed: {exc}"}), 502

    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        payload = {"raw": body}
    return jsonify(payload), status
