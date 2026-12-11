"""运行状态探测（§9.2 自检）：供前端顶部状态芯片展示。

- qie-ai 就绪：`qie_ai status` 能返回 units/ports（可读即视为助手可达）
- 推理机空闲：两路叠加（按项目约定）
  A) opencode 有无运行中会话（本后端流水线忙时直接判忙）
  B) SSH 到推理机读 gpu_busy_percent 连续采样（物理信号兜底）
  任一忙/失败 → 判忙（从严）。SSH 失败不视为忙，降级为"未知"。
"""
from __future__ import annotations

import json
import subprocess
from typing import Any

from .config import settings
from .opencode import OpenCodeClient, OpenCodeError


def qie_ready() -> bool:
    """qie-ai 助手是否可达（能返回 status JSON 即就绪）。"""
    import os
    import shutil

    qie = shutil.which("qie_ai") or os.path.expanduser("~/.local/bin/qie_ai")
    try:
        r = subprocess.run([qie, "status"], capture_output=True, text=True, timeout=10)
        data = json.loads(r.stdout or "{}")
        return isinstance(data, dict) and bool(data.get("units") or data.get("ports"))
    except (ValueError, subprocess.SubprocessError, OSError):
        return False


def sessions_idle() -> bool | None:
    """opencode 是否无运行中会话；不可达返回 None（未知）。"""
    try:
        data = OpenCodeClient().list_sessions()
    except (OpenCodeError, ValueError, OSError):
        return None
    sessions = data if isinstance(data, list) else (data or {}).get("sessions", [])
    for s in sessions or []:
        st = s.get("status") if isinstance(s, dict) else None
        if st in ("running", "busy", "active"):
            return False
    return True


def gpu_idle(samples: int = 3, threshold: int = 90) -> bool | None:
    """SSH 到推理机连续采样 gpu_busy_percent；全低于阈值才算闲。不可达返回 None。"""
    cmd = (
        "cat /sys/class/drm/card*/device/gpu_busy_percent 2>/dev/null | sort -n | tail -1"
    )
    try:
        vals: list[int] = []
        for _ in range(samples):
            r = subprocess.run(
                ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
                 settings.inference_ssh, cmd],
                capture_output=True, text=True, timeout=15,
            )
            if r.returncode != 0:
                return None
            out = (r.stdout or "").strip()
            if out.isdigit():
                vals.append(int(out))
        if not vals:
            return None
        return max(vals) < threshold
    except (subprocess.SubprocessError, OSError):
        return None


def snapshot() -> dict[str, Any]:
    """汇总状态：qie 就绪、推理机空闲（true/false/null=未知）、流水线忙闲。"""
    from . import pipeline

    qie = qie_ready()
    s_idle = sessions_idle()
    g_idle = gpu_idle()
    worker_busy = pipeline.worker.busy

    # 两路叠加：任一明确忙 → 忙；都闲 → 闲；否则未知
    if worker_busy or s_idle is False or g_idle is False:
        idle: bool | None = False
    elif s_idle is True and g_idle is True:
        idle = True
    elif s_idle is True or g_idle is True:
        idle = True if (g_idle is not False) else False
    else:
        idle = None

    return {
        "qie_ready": qie,
        "inference_idle": idle,
        "sessions_idle": s_idle,
        "gpu_idle": g_idle,
        "pipeline_busy": worker_busy,
    }
