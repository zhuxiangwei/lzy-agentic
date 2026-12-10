#!/usr/bin/env python3
"""opencode v2 端到端自测：指定模型，在指定目录真实干活，订阅事件。

用法：
    python v2_selftest.py --model local-llm/Qwen3.8-27B-UD-Q8_K_XL
    python v2_selftest.py --model local-llm/hy4-flash-sq-128 --keep

自审：
1. 只在 --cwd 指定的目录内建测试项目，默认 /tmp/v2-selftest。
2. 不修改 ~/.config 下任何配置。
3. 事件订阅有总时长上限，线程为 daemon，不会阻塞退出。
4. 所有路径字面量或来自参数，不经 shell，无变量拼接。
5. 默认结束时清理测试目录，--keep 可保留以便查看。
"""

from __future__ import annotations

import argparse
import base64
import json
import shutil
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

SERVICE_STATE = Path("/home/zxw/.local/state/opencode/service.json")
TEST_ROOT = Path("/tmp/v2-selftest")


class Client:
    def __init__(self, base: str, password: str) -> None:
        self.base = base
        self.auth = "Basic " + base64.b64encode(
            ("opencode:" + password).encode()
        ).decode()

    def call(self, method: str, path: str, body=None, timeout=60, raw=False):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Authorization", self.auth)
        if data:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                text = resp.read().decode("utf-8", "replace")
                if raw:
                    return resp.status, text
                return resp.status, (json.loads(text) if text else None)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace")[:400]
        except Exception as exc:
            return 0, f"{type(exc).__name__}: {exc}"


def load_client() -> Client:
    state = json.loads(SERVICE_STATE.read_text())
    return Client(state["url"], state["password"])


def prepare_project(root: Path) -> None:
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    (root / "main.py").write_text(
        'def hello():\n    return "hi"\n', encoding="utf-8"
    )
    (root / "README.md").write_text("# selftest\n", encoding="utf-8")


def subscribe(client: Client, session_id: str, events: list, stop: threading.Event) -> None:
    req = urllib.request.Request(
        client.base + "/api/event", method="GET"
    )
    req.add_header("Authorization", client.auth)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            for raw in resp:
                if stop.is_set():
                    break
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                try:
                    event = json.loads(line[5:].strip())
                except json.JSONDecodeError:
                    continue
                if session_id in json.dumps(event, ensure_ascii=False):
                    events.append(event)
    except Exception as exc:
        events.append({"type": "__stream_error__", "detail": str(exc)})


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="local-llm/Qwen3.8-27B-UD-Q8_K_XL")
    parser.add_argument("--cwd", default=str(TEST_ROOT))
    parser.add_argument("--timeout", type=int, default=240)
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()

    provider_id, _, model_id = args.model.partition("/")
    if not model_id:
        print("模型格式应为 provider/model")
        return 2

    client = load_client()
    root = Path(args.cwd)

    print("== 1. 服务 ==")
    status, info = client.call("GET", "/api/info")
    print(" ", status, (info or {}).get("version") if isinstance(info, dict) else info)
    if status != 200:
        return 1

    print("== 2. 准备项目 ==")
    prepare_project(root)
    print("  ", root, [p.name for p in root.iterdir()])

    print("== 3. 建会话（指定目录）==")
    status, res = client.call("POST", "/api/session", {"location": {"directory": str(root)}})
    sid = (res.get("data") or {}).get("id") if isinstance(res, dict) else None
    print("  ", status, sid)
    if not sid:
        print("  ", res)
        return 1
    print("   location:", (res.get("data") or {}).get("location"))

    events: list = []
    stop = threading.Event()
    worker = threading.Thread(
        target=subscribe, args=(client, sid, events, stop), daemon=True
    )
    worker.start()
    time.sleep(1.5)

    print(f"== 4. 发任务（{args.model}）==")
    task = (
        "在 main.py 里新增 add(a, b) 函数，返回两数之和。"
        "不要改动 hello 函数，不要新建其他文件。"
    )
    status, res = client.call(
        "POST",
        "/api/session/" + sid + "/prompt",
        {
            "text": task,
            "model": {"providerID": provider_id, "modelID": model_id},
        },
    )
    print("  ", status, str(res)[:160])

    print("== 5. 等待执行（最多 %ds）==" % args.timeout)
    deadline = time.time() + args.timeout
    finished = False
    while time.time() < deadline:
        time.sleep(2)
        status, session = client.call("GET", "/api/session/" + sid)
        data = session.get("data", {}) if isinstance(session, dict) else {}
        outcome = data.get("outcome")
        if outcome in ("succeeded", "failed", "cancelled"):
            finished = True
            print("   outcome:", outcome)
            break
        print("   ...运行中", int(deadline - time.time()), "s")
    stop.set()
    if not finished:
        print("   超时，尝试中断")
        client.call("POST", "/api/session/" + sid + "/interrupt", {})

    print("== 6. 事件统计 ==")
    counts: dict[str, int] = {}
    for event in events:
        name = event.get("type", "?")
        counts[name] = counts.get(name, 0) + 1
    for name, count in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"   {count:3d}  {name}")
    print("   合计:", len(events))

    print("== 7. 产物检查 ==")
    target = root / "main.py"
    if target.exists():
        content = target.read_text(encoding="utf-8")
        print("   main.py:")
        for line in content.splitlines():
            print("     " + line)
        print("   含 add:", "def add" in content)
    else:
        print("   main.py 不存在")

    print("== 8. 会话汇总 ==")
    status, session = client.call("GET", "/api/session/" + sid)
    data = session.get("data", {}) if isinstance(session, dict) else {}
    print("   title  :", data.get("title"))
    print("   cost   :", data.get("cost"))
    print("   tokens :", json.dumps(data.get("tokens"), ensure_ascii=False))
    print("   time   :", json.dumps(data.get("time"), ensure_ascii=False))

    status, msgs = client.call("GET", "/api/session/" + sid + "/message")
    items = msgs.get("data", []) if isinstance(msgs, dict) else []
    for item in items:
        parts = [p.get("type") for p in item.get("content", []) or []]
        print("   msg:", item.get("type"), parts)

    print("== 9. 清理 ==")
    if args.keep:
        print("   保留测试目录:", root)
    else:
        shutil.rmtree(root, ignore_errors=True)
        print("   已删除测试目录")
    print("   测试会话:", sid, "（数据库将在下一次清理中移除）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
