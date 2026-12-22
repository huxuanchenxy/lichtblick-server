"""Flask blueprint for the point cloud annotation tool (ported from FastAPI).

Instance (3D box) annotation only, stored as JSON files (no database):
  - classes.json   : custom class table
  - instances.json : every box

Routes (url_prefix='/pointcloud'):
  GET  /pointcloud/project
  GET  /pointcloud/points
  GET/PUT  /pointcloud/classes
  GET/POST /pointcloud/instances
  PUT/DELETE /pointcloud/instances/<id>
  POST /pointcloud/export
  <data>  /*                 (static: point files / export downloads)
  /       *                  (static: built frontend, HTML5 history fallback)

Paths are configurable via env / config, defaulting to lightblick-server/pcanno:
  PCANNO_DATA_DIR   (default <project>/pcanno/data)
  PCANNO_FRONTEND_DIR (default <project>/pcanno/frontend)
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from flask import Blueprint, abort, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

from app.pcanno.exporter import run_export
from app.pcanno.store import ClassStore, InstanceStore

bp = Blueprint("pcanno", __name__, url_prefix="/pointcloud")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent  # lightblick-server/

DATA_DIR = Path(os.environ.get("PCANNO_DATA_DIR", PROJECT_ROOT / "pcanno" / "data")).resolve()
FRONTEND_DIR = Path(
    os.environ.get("PCANNO_FRONTEND_DIR", PROJECT_ROOT / "pcanno" / "frontend")
).resolve()

classes_store = ClassStore(DATA_DIR)
instances_store = InstanceStore(DATA_DIR)


def load_meta() -> dict:
    meta_path = DATA_DIR / "meta.json"
    if not meta_path.exists():
        abort(503, description="meta.json not found; run the point cloud preprocess step first")
    return json.loads(meta_path.read_text(encoding="utf-8"))


def _json_body() -> dict:
    data = request.get_json(silent=True)
    if data is None:
        return {}
    if not isinstance(data, dict):
        abort(400, description="request body must be a JSON object")
    return data


def _validate_geometry(center: list, size: list) -> None:
    if len(center) != 3 or len(size) != 3:
        abort(400, description="center and size must have 3 components")
    if any(float(s) <= 0 or float(s) != float(s) for s in size):
        abort(400, description="size components must be positive numbers")


# --- basic --------------------------------------------------------------------
@bp.get("/health")
def health():
    return jsonify({"ok": True, "dataDir": str(DATA_DIR), "hasMeta": (DATA_DIR / "meta.json").exists()})


@bp.get("/project")
def project():
    meta = load_meta()
    meta["classes"] = classes_store.load()
    return jsonify(meta)


@bp.get("/points")
def points():
    path = DATA_DIR / "points.bin"
    if not path.exists():
        abort(404, description="points.bin not found")
    return send_from_directory(DATA_DIR, "points.bin", mimetype="application/octet-stream")


# --- classes ------------------------------------------------------------------
@bp.get("/classes")
def get_classes():
    return jsonify({"classes": classes_store.load()})


@bp.put("/classes")
def put_classes():
    payload = _json_body()
    classes = payload.get("classes")
    if not isinstance(classes, list):
        abort(400, description="classes must be a list")
    normalised = [
        {"id": int(c["id"]), "name": str(c.get("name", "")), "color": str(c.get("color", "#8a8a8a"))}
        for c in classes
    ]
    ids = [c["id"] for c in normalised]
    if len(ids) != len(set(ids)):
        abort(400, description="duplicate class ids")
    return jsonify({"classes": classes_store.save(normalised)})


# --- instances ----------------------------------------------------------------
@bp.get("/instances")
def get_instances():
    return jsonify({"instances": instances_store.load(), "classes": classes_store.load()})


@bp.post("/instances")
def create_instance():
    payload = _json_body()
    if "center" not in payload or "size" not in payload:
        abort(400, description="center and size are required")
    _validate_geometry(payload["center"], payload["size"])
    return jsonify(instances_store.create(payload))


@bp.put("/instances/<inst_id>")
def update_instance(inst_id: str):
    payload = _json_body()
    patch = {k: v for k, v in payload.items() if v is not None}
    if "center" in patch or "size" in patch:
        existing = instances_store.get(inst_id)
        if existing is None:
            abort(404, description="instance not found")
        _validate_geometry(patch.get("center", existing["center"]), patch.get("size", existing["size"]))
    inst = instances_store.update(inst_id, patch)
    if inst is None:
        abort(404, description="instance not found")
    return jsonify(inst)


@bp.delete("/instances/<inst_id>")
def delete_instance(inst_id: str):
    if not instances_store.delete(inst_id):
        abort(404, description="instance not found")
    return jsonify({"ok": True})


# --- export -------------------------------------------------------------------
@bp.post("/export")
def export():
    payload = _json_body()
    padding = float(payload.get("padding", 0.0) or 0.0)

    meta = load_meta()
    source = Path(meta["sourcePly"])
    if not source.is_absolute():
        source = (PROJECT_ROOT / source).resolve()
    if not source.exists():
        abort(404, description=f"source PLY not found: {source}")

    instances = instances_store.load()
    if not instances:
        abort(400, description="no instances to export")

    stamp = time.strftime("%Y%m%d_%H%M%S")
    out_dir = DATA_DIR / "exports" / stamp
    try:
        result = run_export(source, instances, classes_store.load(), out_dir, pad=padding)
    except Exception as exc:  # surface parse errors to the client
        abort(500, description=f"export failed: {exc}")

    result["downloads"] = {f: f"/pointcloud/exports/{stamp}/{f}" for f in result["files"]}
    return jsonify(result)


# --- /api/health moved above ---------------------------------------------------


# --- static mounts (registered in create_app via helper below) -----------------
def _serve_from(base: Path, filename: str, html: bool = False):
    if not filename:
        if html:
            return send_from_directory(base, "index.html")
        abort(404)
    target = base / filename
    if html and not target.is_file():
        return send_from_directory(base, "index.html")
    return send_from_directory(base, filename, conditional=True)


def register_static(app):
    """Mount the data dir under /pointcloud/exports and the built frontend under /.

    Must be called after the blueprint is registered so /pointcloud routes win.
    """

    @app.errorhandler(HTTPException)
    def _pcanno_http_error(err):
        # Return JSON (like the original FastAPI app) for pointcloud errors so the
        # frontend can read .detail / .message instead of an HTML page.
        if request.path.startswith("/pointcloud/"):
            return jsonify({"detail": err.description, "status": err.code}), err.code
        return err

    @app.get("/pointcloud/exports/<path:filename>")
    def pcanno_load(filename):
        return _serve_from(DATA_DIR / "exports", filename)

    @app.get("/pointcloud/exports")
    def pcanno_load_root():
        abort(404)

    if FRONTEND_DIR.exists():
        # 兜底把构建产物挂在 / 下，但只能兜「前端页面的路径」：
        #   /             -> index.html
        #   /assets/*     -> 静态资源
        #   /xxxx         -> 回 index.html（SPA 的 history 路由）
        # Flask 已注册的路由优先匹配，不会走到这里（如 /other/exports、/task/convert）。
        # 只有真正没注册的路径才回首页；所以前端拼错接口地址时，拿到的仍是首页 HTML，
        # 排查时请看「返回的 Content-Type 不是 application/json」。
        # 带扩展名的路径直接按静态文件找，找不到就 404，别把 xxx.js 回成首页。
        def pcanno_frontend(filename=""):
            name = (filename or "").lstrip("/")
            ext = os.path.splitext(name)[1].lower()
            if ext and ext != ".html":
                if (FRONTEND_DIR / name).is_file():
                    return send_from_directory(FRONTEND_DIR, name, conditional=True)
                abort(404, description=f"static file not found: {name}")
            return _serve_from(FRONTEND_DIR, name, html=True)

        # 路由注册放在这里，函数本身定义在外层，避免闭包每次重新定义
        app.add_url_rule("/", "pcanno_frontend_root", pcanno_frontend)
        app.add_url_rule("/<path:filename>", "pcanno_frontend", pcanno_frontend)
