"""模型与调度（§5）：角色→模型映射、qie-ai 底座切换。

四模型串行：A=Hy4-Flash(strata hy4)、B=Qwen4-35B(llamacpp)、
C=Inkling-2-Mini(strata inkling)、D=Qwen3.8-27B(llamacpp)。
qie_ai 只切底座，模型由 opencode 的 providerID/modelID 指定。
"""
from __future__ import annotations

import json
import subprocess
import time
from typing import Any

from .config import settings

# provider 由全局网络设定决定（§2.1）：lan-llm 内网 / wan-llm 外网，默认内网
def current_provider() -> str:
    net = settings.load_runtime().get("network", "lan-llm")
    return net if net in ("lan-llm", "wan-llm") else "lan-llm"

# §5 模型表：角色 → 模型 ID 后段 / qie-ai 底座 / 事件用名
# ornith 走 Windows 侧 OpenAI 兼容 API，不经 opencode、不切底座，仅用于取名。
MODELS: dict[str, dict[str, str]] = {
    "ornith": {"id": "ornith", "base": "", "name": "ornith"},
    "A": {"id": "hy4-flash-sq-128", "base": "strata hy4", "name": "hy4flash"},
    "B": {"id": "Qwen4-35B-A3B-BF16", "base": "llamacpp", "name": "qwen4-35b"},
    "C": {"id": "inkling-2-mini-sq-20", "base": "strata inkling", "name": "inkling-2-mini"},
    "D": {"id": "Qwen3.8-27B-UD-Q8_K_XL", "base": "llamacpp", "name": "qwen3.8-27b"},
}


def _qie_ai() -> str:
    import os
    import shutil
    return shutil.which("qie_ai") or os.path.expanduser("~/.local/bin/qie_ai")


def ensure_base(base: str) -> None:
    """qie-ai 确保推理底座（如 'strata hy4'）；已是目标则跳过，否则切换（整机重启）。"""
    qie = _qie_ai()
    unit = base.replace(" ", "-")
    try:
        r = subprocess.run([qie, "status"], capture_output=True,
                           text=True, timeout=30)
        units = json.loads(r.stdout).get("units", {})
    except (ValueError, subprocess.SubprocessError, OSError):
        units = {}
    current = next((n for n, u in units.items()
                    if isinstance(u, dict) and u.get("active") == "active"), None)
    if current == unit:
        return
    subprocess.run([qie, *base.split()], capture_output=True,
                   text=True, timeout=60)
    time.sleep(30)  # 等推理机整机重启


def switch_model(role: str) -> dict[str, str]:
    """按角色切 qie-ai 底座，返回 opencode 的 model 参数 {id, providerID}。"""
    if role not in MODELS:
        raise ValueError(f"未知模型角色: {role}")
    cfg = MODELS[role]
    ensure_base(cfg["base"])
    return {"id": cfg["id"], "providerID": current_provider()}


def model_name(role: str) -> str:
    if role not in MODELS:
        raise ValueError(f"未知模型角色: {role}")
    return MODELS[role]["name"]
