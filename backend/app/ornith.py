"""Ornith 客户端（§5/§5.1/§7.2）：Windows 侧直接调用，OpenAI 兼容 API。

Ornith 只用于任务书阶段（生成 + 就地审核），不经 opencode：
- 启停：调 Windows 侧 `C:\\local-desk\\start_ornith.ps1`（后台 + health 轮询 + 用完停止）
- 调用：`POST /v1/chat/completions`，**不传 tools 定义**，从源头禁止工具请求
- 若仍返回 tool_calls → 按阻塞处理（绝不执行工具、绝不提权）

从 WSL 访问 Windows 服务：脚本默认绑 127.0.0.1，WSL 连不到；
启动时把 BindHost 改写为 0.0.0.0（或 WSL 网关 IP），用网关访问。
"""
from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ORNYTH_PORT = 8094
ORNYTH_MODEL = "ornith"
ORNYTH_SCRIPT = r"C:\local-desk\start_ornith.ps1"
POWERSHELL = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"


class OrnithError(RuntimeError):
    """Ornith 调用/启停失败。"""


def _wsl_gateway() -> str | None:
    """取 WSL 默认网关（Windows 主机 IP），用于访问 Windows 侧服务。"""
    try:
        out = subprocess.run(["ip", "route", "show", "default"],
                             capture_output=True, text=True, timeout=5).stdout
    except (subprocess.SubprocessError, OSError):
        return None
    parts = out.split()
    if "via" in parts:
        i = parts.index("via")
        if i + 1 < len(parts):
            return parts[i + 1]
    return None


class OrnithClient:
    """Ornith 任务书客户端。host 默认用 WSL 网关，也可由环境变量覆盖。"""

    def __init__(self, host: str | None = None, port: int = ORNYTH_PORT,
                 script: str = ORNYTH_SCRIPT) -> None:
        self.host = host or os.environ.get("LZY_ORNITH_HOST") or _wsl_gateway() or "127.0.0.1"
        self.port = int(os.environ.get("LZY_ORNITH_PORT", port))
        self.script = os.environ.get("LZY_ORNITH_SCRIPT", script)
        self._started_here = False

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    # ── 健康检查 ──
    def health(self) -> bool:
        try:
            with urllib.request.urlopen(f"{self.base_url}/health", timeout=3) as r:
                return r.status == 200
        except (urllib.error.URLError, OSError, ValueError):
            return False

    def ensure_started(self, timeout: int = 180) -> None:
        """已在跑则复用；否则调 Windows 脚本后台启动并轮询就绪。"""
        if self.health():
            return
        ps = Path(POWERSHELL)
        if not ps.exists():
            raise OrnithError(f"找不到 PowerShell：{POWERSHELL}")
        # 后台启动脚本；BindHost=0.0.0.0 让 WSL 可达
        cmd = (
            f"Start-Process -FilePath 'powershell.exe' -WindowStyle Hidden "
            f"-ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File',"
            f"'{self.script}','-Port','{self.port}','-BindHost','0.0.0.0'"
        )
        try:
            subprocess.run([str(ps), "-NoProfile", "-Command", cmd],
                           capture_output=True, timeout=30)
        except (subprocess.SubprocessError, OSError) as exc:
            raise OrnithError(f"启动 Ornith 失败: {exc}") from exc
        self._started_here = True
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.health():
                return
            time.sleep(5)
        raise OrnithError(f"Ornith 启动超时（{timeout}s）未就绪：{self.base_url}")

    def stop(self) -> None:
        """停止本客户端启动的 Ornith（按端口找监听进程杀掉）。"""
        if not self._started_here:
            return
        ps = Path(POWERSHELL)
        if not ps.exists():
            return
        cmd = (
            f"$c=Get-NetTCPConnection -LocalPort {self.port} -State Listen "
            f"-ErrorAction SilentlyContinue; if($c){{ $c | ForEach-Object "
            f"{{ Stop-Process -Id $_.OwningProcess -Force }} }}"
        )
        try:
            subprocess.run([str(ps), "-NoProfile", "-Command", cmd],
                           capture_output=True, timeout=30)
        except (subprocess.SubprocessError, OSError):
            pass
        self._started_here = False

    # ── 调用 ──
    def chat(self, prompt: str, *, max_tokens: int = 24576,
             temperature: float = 0.6, timeout: int = 3600) -> str:
        """OpenAI 兼容调用；**不传 tools**，无工具请求能力。"""
        body: dict[str, Any] = {
            "model": ORNYTH_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": False,
        }
        data = json.dumps(body).encode()
        req = urllib.request.Request(
            f"{self.base_url}/v1/chat/completions", data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = json.loads(r.read())
        except urllib.error.HTTPError as exc:
            raise OrnithError(f"Ornith HTTP {exc.code}: {exc.read().decode()[:200]}") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise OrnithError(f"Ornith 请求失败: {exc}") from exc

        choices = raw.get("choices") or []
        if not choices:
            raise OrnithError(f"Ornith 无返回内容: {str(raw)[:200]}")
        msg = choices[0].get("message") or {}
        # 工具请求一律视为异常：任务书阶段不该有工具
        if msg.get("tool_calls"):
            raise OrnithError("Ornith 返回了 tool_calls，按阻塞处理（不执行工具）")
        content = msg.get("content") or ""
        finish = choices[0].get("finish_reason")
        if finish == "length":
            # 被输出上限截断，内容不完整，按失败处理让流水线转人工
            raise OrnithError("Ornith 输出被截断（finish_reason=length）")
        return content
