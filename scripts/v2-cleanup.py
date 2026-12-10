#!/usr/bin/env python3
"""清理 opencode v2 测试数据。

自审：
1. 只操作 /home/zxw/.local/share/opencode 与 state 下的运行数据。
2. 不动 /home/zxw/.config/opencode（配置与模型定义）。
3. 先停服务再删文件，删完重启服务。
4. 全部字面量路径，无 shell 变量，无 rm -rf 通配。
"""

import shutil
import subprocess
from pathlib import Path

OC = "/home/zxw/.opencode/bin/opencode"
DATA = Path("/home/zxw/.local/share/opencode")
STATE = Path("/home/zxw/.local/state/opencode")


def run(*args, timeout=60):
    try:
        result = subprocess.run(
            [OC, *args], capture_output=True, text=True, timeout=timeout
        )
        return (result.stdout or "") + (result.stderr or "")
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"


print("== 1. 清理前的会话 ==")
print(run("session", "list")[:1200])

print("== 2. 停止服务 ==")
print(run("service", "stop"))

print("== 3. 删除会话库与运行数据 ==")
for name in ("opencode.db", "opencode.db-wal", "opencode.db-shm"):
    target = DATA / name
    if target.exists():
        target.unlink()
        print("  deleted", target)
    else:
        print("  absent ", target)

for name in ("log", "tool-output", "snapshot"):
    target = DATA / name
    if target.exists():
        shutil.rmtree(target)
        print("  deleted", target)
    else:
        print("  absent ", target)

for name in ("prompt-history.jsonl", "model.json"):
    target = STATE / name
    if target.exists():
        target.unlink()
        print("  deleted", target)
    else:
        print("  absent ", target)

print("== 4. 重启服务 ==")
print(run("service", "start"))

print("== 5. 验证配置仍在 ==")
print(run("models")[:400])

print("== 6. 验证会话已清空 ==")
print(run("session", "list")[:400])
