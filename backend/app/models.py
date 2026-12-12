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

# 底座切换总超时（秒）：qie_ai 命令等待与就绪轮询共用此值
SWITCH_TIMEOUT = 300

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


def _base_status() -> dict[str, Any]:
    """读 qie-ai status；不可达返回空字典。"""
    try:
        r = subprocess.run([_qie_ai(), "status"], capture_output=True,
                           text=True, timeout=30)
        return json.loads(r.stdout)
    except (ValueError, subprocess.SubprocessError, OSError):
        return {}


def _target_ready(data: dict[str, Any], unit: str) -> bool:
    """目标底座 active 且推理端口就绪（§5：必须等就绪才继续）。"""
    units = data.get("units") or {}
    active = isinstance(units.get(unit), dict) and units[unit].get("active") == "active"
    ports = data.get("ports") or {}
    return active and bool(ports.get("8080"))


def ensure_base(base: str) -> None:
    """qie-ai 确保推理底座（如 'strata hy4'）；已是目标则跳过，否则切换并等就绪。

    切换 = 整机重启 27–55s；切换期间不发起其他调用，必须等目标底座
    active 且端口就绪才返回，否则抛异常（由流水线置 aborted）。
    """
    unit = base.replace(" ", "-")
    if _target_ready(_base_status(), unit):
        return
    # 切换耗时不固定（整机重启 + 服务加载），命令等待与就绪轮询共用
    # SWITCH_TIMEOUT（300s）。命令超时不立即判失败——以轮询"目标底座 active
    # + 推理端口就绪"为准；只有就绪检查也超时才算真正失败。
    try:
        subprocess.run([_qie_ai(), *base.split()], capture_output=True,
                       text=True, timeout=SWITCH_TIMEOUT)
    except subprocess.TimeoutExpired:
        pass  # 命令未返回，转由下面的就绪轮询判定
    except (subprocess.SubprocessError, OSError):
        pass  # 同上：以轮询结果为准
    deadline = time.monotonic() + SWITCH_TIMEOUT
    while time.monotonic() < deadline:
        time.sleep(2)
        data = _base_status()
        if _target_ready(data, unit):
            return
    raise RuntimeError(f"底座 {base} 切换后 {SWITCH_TIMEOUT} 秒内未就绪")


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
