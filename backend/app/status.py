"""运行状态探测（v4 §9.2）：供顶部状态芯片展示。

只报告三项：qie-ai 助手可达、opencode serve 鉴权可用、流水线忙闲。
不做 GPU / 会话空闲判定。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess

from .opencode import OpenCodeClient, OpenCodeError


def qie_ready() -> bool:
    """qie-ai 助手是否可达（能返回 status JSON 即就绪）。"""
    qie = shutil.which("qie_ai") or os.path.expanduser("~/.local/bin/qie_ai")
    try:
        r = subprocess.run([qie, "status"], capture_output=True, text=True, timeout=10)
        data = json.loads(r.stdout or "{}")
        return isinstance(data, dict) and bool(data.get("units") or data.get("ports"))
    except (ValueError, subprocess.SubprocessError, OSError):
        return False


def opencode_ready() -> bool:
    """opencode serve 是否鉴权可访问。"""
    try:
        OpenCodeClient().info()
        return True
    except (OpenCodeError, ValueError, OSError):
        return False


def snapshot() -> dict[str, bool]:
    from . import pipeline

    return {
        "qie_ready": qie_ready(),
        "opencode_ready": opencode_ready(),
        "pipeline_busy": bool(pipeline.worker.busy),
    }
