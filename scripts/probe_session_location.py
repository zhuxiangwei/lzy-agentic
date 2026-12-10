#!/usr/bin/env python3
"""探测建会话时指定 working directory 的正确字段。

自审：
1. 只创建会话，不发消息、不执行命令。
2. 每个候选字段试一次，输出返回的 location.directory。
3. 不删除任何数据（会话留给后续清理脚本）。
"""

import base64
import json
import urllib.error
import urllib.request
from pathlib import Path

STATE = Path("/home/zxw/.local/state/opencode/service.json")
state = json.loads(STATE.read_text())
BASE = state["url"]
AUTH = "Basic " + base64.b64encode(
    ("opencode:" + state["password"]).encode()
).decode()

TARGET = "/tmp/v2-selftest"

candidates = [
    ("directory", {"directory": TARGET}),
    ("location.directory", {"location": {"directory": TARGET}}),
    ("cwd", {"cwd": TARGET}),
    ("path", {"path": TARGET}),
    ("worktree", {"worktree": TARGET}),
]


def create(body):
    data = json.dumps(body).encode()
    req = urllib.request.Request(BASE + "/api/session", data=data, method="POST")
    req.add_header("Authorization", AUTH)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")[:200]
    except Exception as exc:
        return 0, f"{type(exc).__name__}: {exc}"


for name, body in candidates:
    status, res = create(body)
    loc = None
    if isinstance(res, dict):
        loc = (res.get("data") or {}).get("location")
    print(f"{name:20} status={status} location={loc}")

print("\n对照：默认空 body")
status, res = create({})
print("default              status=%s location=%s" % (
    status, (res.get("data") or {}).get("location") if isinstance(res, dict) else res
))
