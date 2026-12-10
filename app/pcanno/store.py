"""JSON-file storage for point-cloud annotation data (no database).

Two files under the data dir:
  classes.json   -- the custom class table (6 initial classes)
  instances.json -- every 3D box instance

All writes are atomic (temp file + os.replace) and serialized by a lock, so
several people editing over the LAN do not corrupt the file. Each save also
keeps a rolling backup at <name>.bak.json.
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

_LOCK = threading.RLock()

DEFAULT_CLASSES = [
    {"id": 0, "name": "未标注", "color": "#8a8a8a"},
    {"id": 1, "name": "地面", "color": "#8f9aa6"},
    {"id": 2, "name": "建筑", "color": "#f28c3f"},
    {"id": 3, "name": "植被", "color": "#4cc06a"},
    {"id": 4, "name": "道路", "color": "#5aa0e0"},
    {"id": 5, "name": "车辆", "color": "#e05a5a"},
    {"id": 6, "name": "设施", "color": "#c56cf0"},
]


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _atomic_write(path: Path, data: Any) -> None:
    tmp = path.with_name(path.name + ".tmp")
    text = json.dumps(data, ensure_ascii=False, indent=2)
    tmp.write_text(text, encoding="utf-8")
    if path.exists():
        shutil.copyfile(path, path.with_name(path.name.replace(".json", ".bak.json")))
    os.replace(tmp, path)


def _read_json(path: Path) -> Any | None:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


# --------------------------------------------------------------------- classes
class ClassStore:
    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "classes.json"

    def load(self) -> list[dict]:
        with _LOCK:
            data = _read_json(self.path)
            if data is None:
                data = {"classes": DEFAULT_CLASSES}
                _atomic_write(self.path, data)
                return [dict(c) for c in DEFAULT_CLASSES]
            return data.get("classes", [])

    def save(self, classes: list[dict]) -> list[dict]:
        with _LOCK:
            # Guarantee the reserved "未标注" class (id 0) always exists.
            if not any(int(c.get("id", -1)) == 0 for c in classes):
                classes.insert(0, dict(DEFAULT_CLASSES[0]))
            _atomic_write(self.path, {"classes": classes, "updatedAt": _now()})
            return classes

    def next_id(self, classes: list[dict] | None = None) -> int:
        classes = classes if classes is not None else self.load()
        return max([int(c.get("id", 0)) for c in classes] + [0]) + 1


# ------------------------------------------------------------------- instances
class InstanceStore:
    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "instances.json"

    def _doc(self) -> dict:
        data = _read_json(self.path)
        if data is None:
            return {"version": 1, "updatedAt": _now(), "instances": []}
        return data

    def load(self) -> list[dict]:
        with _LOCK:
            return self._doc().get("instances", [])

    def get(self, inst_id: str) -> dict | None:
        for inst in self.load():
            if inst.get("id") == inst_id:
                return inst
        return None

    def create(self, payload: dict) -> dict:
        with _LOCK:
            doc = self._doc()
            now = _now()
            inst = {
                "id": "inst_" + uuid.uuid4().hex[:10],
                "classId": int(payload.get("classId", 0)),
                "name": payload.get("name") or "新实例",
                "center": [float(v) for v in payload["center"]],
                "size": [float(v) for v in payload["size"]],
                "yaw": float(payload.get("yaw", 0.0)),
                "note": payload.get("note", ""),
                "createdBy": payload.get("createdBy", "local"),
                "createdAt": now,
                "updatedAt": now,
            }
            doc["instances"].append(inst)
            doc["updatedAt"] = now
            _atomic_write(self.path, doc)
            return inst

    def update(self, inst_id: str, payload: dict, keep_order: bool = True) -> dict | None:
        with _LOCK:
            doc = self._doc()
            for inst in doc["instances"]:
                if inst.get("id") != inst_id:
                    continue
                for key in ("classId", "name", "center", "size", "yaw", "note"):
                    if key in payload:
                        inst[key] = payload[key]
                if "classId" in payload:
                    inst["classId"] = int(inst["classId"])
                if "center" in payload:
                    inst["center"] = [float(v) for v in inst["center"]]
                if "size" in payload:
                    inst["size"] = [float(v) for v in inst["size"]]
                if "yaw" in payload:
                    inst["yaw"] = float(inst["yaw"])
                inst["updatedAt"] = _now()
                doc["updatedAt"] = inst["updatedAt"]
                # keep_order means the list order is the creation order; never resort.
                _atomic_write(self.path, doc)
                return inst
        return None

    def delete(self, inst_id: str) -> bool:
        with _LOCK:
            doc = self._doc()
            before = len(doc["instances"])
            doc["instances"] = [i for i in doc["instances"] if i.get("id") != inst_id]
            if len(doc["instances"]) == before:
                return False
            doc["updatedAt"] = _now()
            _atomic_write(self.path, doc)
            return True
