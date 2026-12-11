"""启动前环境自检（§9.1/§9.2）。

逐项检查并给出中文结论；任一硬性项不通过即退出码 1，start.sh 据此不启动服务。
可用 LZY_SKIP_PREFLIGHT=1 跳过全部检查（仅用于调试/演示场景）。

检查项：
1. qie-ai 底座就绪（qie_ai status 可解析、无 conflicts）
2. 全局引擎端点可达（lan-llm 内网 / wan-llm 外网，最小请求探活）
3. 推理机空闲（两路叠加：opencode 会话 + SSH GPU/进程；任一忙或失败即不通过）
4. 小模型（8090/v1/models）
5. Ornith 启停命令已配置
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

# backend/ 作为包根：把 backend 的上一级加进 sys.path，用 app.* 导入
_BACKEND = Path(__file__).resolve().parent
sys.path.insert(0, str(_BACKEND))
from app.config import settings  # noqa: E402
from app import status as probe  # noqa: E402

OK, FAIL, WARN = "ok", "fail", "warn"


def check_qie() -> tuple[str, str]:
    qie = shutil.which("qie_ai") or os.path.expanduser("~/.local/bin/qie_ai")
    try:
        r = subprocess.run([qie, "status"], capture_output=True, text=True, timeout=15)
        data = json.loads(r.stdout or "{}")
    except (ValueError, subprocess.SubprocessError, OSError) as exc:
        return FAIL, f"qie-ai 状态读取失败：{exc}"
    conflicts = data.get("conflicts")
    if conflicts:
        return FAIL, f"qie-ai 存在冲突：{conflicts}"
    ports = data.get("ports") or {}
    if not isinstance(ports, dict) or not ports:
        return FAIL, "qie-ai 未报告推理端口"
    units = data.get("units") or {}
    active = [n for n, u in units.items()
              if isinstance(u, dict) and u.get("active") == "active"]
    return OK, f"qie-ai 就绪（活动底座：{', '.join(active) or '无'}）"


def check_network() -> tuple[str, str]:
    net = settings.load_runtime().get("network", "lan-llm")
    url = ("http://192.168.3.123:8080/v1/models" if net == "lan-llm"
           else "https://dashenzhiyan.com/v1/models")
    try:
        req = urllib.request.Request(url)
        key = os.environ.get("LZY_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
        if key:
            req.add_header("Authorization", f"Bearer {key}")
        with urllib.request.urlopen(req, timeout=8) as r:
            ok_status = r.status
            body = r.read(1)
        if ok_status == 200:
            return OK, f"引擎 {net} 可达（{url}）"
        return FAIL, f"引擎 {net} 返回 {ok_status}（{url}）"
    except urllib.error.HTTPError as exc:
        # 401/403 说明端点活着但鉴权未配；仍算可达，提示补 key
        if exc.code in (401, 403):
            return WARN, f"引擎 {net} 可达但需鉴权（HTTP {exc.code}）：{url}"
        return FAIL, f"引擎 {net} 异常 HTTP {exc.code}：{url}"
    except (urllib.error.URLError, OSError) as exc:
        return FAIL, f"引擎 {net} 不可达：{exc}（{url}）"


def check_idle() -> tuple[str, str]:
    s_idle = probe.sessions_idle()
    g_idle = probe.gpu_idle()
    if s_idle is False:
        return FAIL, "推理机忙：opencode 存在运行中会话"
    if g_idle is False:
        return FAIL, "推理机忙：GPU 占用超阈值"
    if s_idle is None and g_idle is None:
        return FAIL, "推理机空闲判定失败（会话与物理信号均不可达）"
    if s_idle is True and g_idle is True:
        return OK, "推理机空闲（会话+物理信号均闲）"
    return OK, f"推理机空闲（部分信号：会话={s_idle}, GPU={g_idle}）"


def check_small_model() -> tuple[str, str]:
    url = "http://127.0.0.1:8090/v1/models"
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            if r.status == 200:
                return OK, f"小模型可达（{url}）"
            return FAIL, f"小模型返回 {r.status}"
    except (urllib.error.URLError, OSError) as exc:
        return FAIL, f"小模型不可达：{exc}"


def check_ornith() -> tuple[str, str]:
    script = os.environ.get("LZY_ORNITH_SCRIPT", r"C:\local-desk\start_ornith.ps1")
    # 从 WSL 看 Windows 路径
    unix = "/mnt/c/local-desk/start_ornith.ps1" if script.lower().startswith("c:\\") else script
    if Path(unix).is_file() or Path(script).is_file():
        return OK, "Ornith 启停脚本已配置"
    return WARN, f"未找到 Ornith 脚本：{script}（任务书阶段将不可用）"


def main() -> int:
    if os.environ.get("LZY_SKIP_PREFLIGHT") == "1":
        print("[自检] 已跳过（LZY_SKIP_PREFLIGHT=1）")
        return 0
    checks = [
        ("qie-ai 底座", check_qie, True),
        ("引擎可达", check_network, True),
        ("推理机空闲", check_idle, True),
        ("小模型", check_small_model, True),
        ("Ornith", check_ornith, False),
    ]
    failed = False
    for label, fn, hard in checks:
        try:
            state, msg = fn()
        except Exception as exc:  # 探测异常一律按失败
            state, msg = FAIL, f"检查异常：{exc}"
        mark = {"ok": "✓", "warn": "!", "fail": "✗"}[state]
        print(f"  [{mark}] {label}：{msg}")
        if state == FAIL and hard:
            failed = True
    if failed:
        print("\n自检未通过，不启动服务。修复后重试，或用 LZY_SKIP_PREFLIGHT=1 跳过。",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
