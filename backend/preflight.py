"""启动前环境自检（v4 §9.1/§9.2）。

仅两项硬性检查，任一不通过即退出码 1，start.sh 据此不启动服务：
1. qie-ai 可用：qie_ai status 能返回 JSON 即通过，不解析忙闲/单元细节。
2. opencode serve 正常：带鉴权探活 127.0.0.1:49374；未运行则先拉起
   `opencode serve --service`，拉起失败才退出。

其余依赖不做启动预检：Ornith 用时直接重启；A–D 模型经 opencode 调用，
opencode 报错即终止；底座切换在执行期进行（v4 §9.2）。
可用 LZY_SKIP_PREFLIGHT=1 跳过全部检查（调试/演示用）。
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

_BACKEND = Path(__file__).resolve().parent
sys.path.insert(0, str(_BACKEND))

OK, FAIL = "ok", "fail"
OPENCODE_BIN = Path.home() / ".opencode" / "bin" / "opencode"
SERVICE_URL = "http://127.0.0.1:49374"
SERVICE_JSON = [
    Path.home() / ".local" / "state" / "opencode" / "service.json",
    Path.home() / ".config" / "opencode" / "service.json",
]


def _load_service() -> tuple[str, str]:
    """取 serve 的 url 与密码；兼容两处 service.json，优先含 password 的。"""
    url, password = SERVICE_URL, ""
    for p in SERVICE_JSON:
        if not p.is_file():
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        if data.get("url"):
            url = data["url"]
        if data.get("password") and not password:
            password = data["password"]
    return url, password


def _probe_opencode() -> tuple[bool, str]:
    """带鉴权探活；401 也视为 serve 存活（鉴权配置问题由调用方暴露）。"""
    url, password = _load_service()
    req = urllib.request.Request(f"{url.rstrip('/')}/api/info")
    if password:
        auth = base64.b64encode(f"opencode:{password}".encode()).decode()
        req.add_header("Authorization", f"Basic {auth}")
    try:
        with urllib.request.urlopen(req, timeout=4) as r:
            return True, f"serve 正常（HTTP {r.status}）"
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return True, f"serve 存活但鉴权未通过（HTTP {exc.code}）"
        return False, f"serve 异常 HTTP {exc.code}"
    except (urllib.error.URLError, OSError) as exc:
        return False, f"serve 不可达：{exc}"


def check_qie() -> tuple[str, str]:
    qie = shutil.which("qie_ai") or str(Path.home() / ".local" / "bin" / "qie_ai")
    try:
        r = subprocess.run([qie, "status"], capture_output=True, text=True, timeout=15)
        json.loads(r.stdout or "{}")
    except (ValueError, subprocess.SubprocessError, OSError) as exc:
        return FAIL, f"qie-ai 状态读取失败：{exc}"
    return OK, "qie-ai 可用"


def check_opencode_serve() -> tuple[str, str]:
    alive, msg = _probe_opencode()
    if alive:
        return OK, msg
    if not OPENCODE_BIN.is_file():
        return FAIL, f"serve 未运行且找不到 opencode：{OPENCODE_BIN}（{msg}）"
    print(f"  [i] serve 未运行，正在拉起：{OPENCODE_BIN} serve --service")
    try:
        subprocess.Popen(
            [str(OPENCODE_BIN), "serve", "--service"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        return FAIL, f"serve 拉起失败：{exc}"
    for _ in range(20):
        time.sleep(0.5)
        alive, msg = _probe_opencode()
        if alive:
            return OK, f"serve 已拉起（{msg}）"
    return FAIL, f"serve 拉起后仍不可用：{msg}"


def main() -> int:
    if os.environ.get("LZY_SKIP_PREFLIGHT") == "1":
        print("[自检] 已跳过（LZY_SKIP_PREFLIGHT=1）")
        return 0
    failed = False
    for label, fn in (("qie-ai 可用", check_qie), ("opencode serve", check_opencode_serve)):
        try:
            state, msg = fn()
        except Exception as exc:  # 探测异常一律按失败
            state, msg = FAIL, f"检查异常：{exc}"
        print(f"  [{'✓' if state == OK else '✗'}] {label}：{msg}")
        if state == FAIL:
            failed = True
    if failed:
        print("\n自检未通过，不启动服务。修复后重试。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
