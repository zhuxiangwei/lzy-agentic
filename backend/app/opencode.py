"""opencode 客户端（§5/§8）：HTTP Basic 认证 + v2 API 封装。

opencode serve（--service）用 HTTP Basic 认证，用户名固定 `opencode`，
密码取自 service.json（--service 模式）或 OPENCODE_SERVER_PASSWORD。
v2 路由全在 /api/*，多数响应形如 {"data": ...}。
"""
from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


class OpenCodeError(RuntimeError):
    """opencode API 调用失败。"""


class OpenCodeClient:
    def __init__(self, base_url: str = "http://127.0.0.1:49374",
                 password: str | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.password = password if password is not None else self._load_password()
        self._auth = base64.b64encode(
            f"opencode:{self.password}".encode()).decode()

    def _load_password(self) -> str:
        # --service 模式密码在 service.json；普通 serve 用环境变量
        for p in (Path(os.path.expanduser("~/.config/opencode/service.json")),):
            if p.exists():
                try:
                    return json.loads(p.read_text()).get("password", "")
                except ValueError:
                    pass
        return os.environ.get("OPENCODE_SERVER_PASSWORD", "")

    def _request(self, method: str, path: str, body: Any = None) -> Any:
        url = f"{self.base_url}{path}"
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", f"Basic {self._auth}")
        if body is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
        except urllib.error.HTTPError as exc:
            raise OpenCodeError(f"{method} {path}: {exc.code} "
                                f"{exc.read().decode()[:200]}") from exc
        return json.loads(raw) if raw else {}

    def _data(self, method: str, path: str, body: Any = None) -> Any:
        resp = self._request(method, path, body)
        return resp.get("data", resp) if isinstance(resp, dict) else resp

    # ── 基础 ──
    def info(self) -> dict[str, Any]:
        return self._request("GET", "/api/info")

    def list_sessions(self, **params: Any) -> Any:
        q = "&".join(f"{k}={v}" for k, v in params.items())
        return self._data("GET", f"/api/session{'?' + q if q else ''}")

    def create_session(self, directory: str | None = None,
                       model: dict[str, Any] | None = None,
                       agent: str | None = None,
                       permissions: dict[str, Any] | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {}
        if directory:
            body["location"] = {"directory": str(directory)}
        if model:
            body["model"] = model
        if agent:
            body["agent"] = agent
        if permissions:
            body["permissions"] = permissions
        return self._data("POST", "/api/session", body)

    def get_session(self, session_id: str) -> dict[str, Any]:
        return self._data("GET", f"/api/session/{session_id}")

    def delete_session(self, session_id: str) -> None:
        self._request("DELETE", f"/api/session/{session_id}")

    # ── 会话内 ──
    def prompt(self, session_id: str, text: str,
               files: list[dict[str, Any]] | None = None) -> Any:
        body: dict[str, Any] = {"text": text}
        if files:
            body["files"] = files
        return self._data("POST", f"/api/session/{session_id}/prompt", body)

    def messages(self, session_id: str) -> Any:
        return self._data("GET", f"/api/session/{session_id}/message?order=asc")

    def interrupt(self, session_id: str) -> Any:
        return self._data("POST", f"/api/session/{session_id}/interrupt")

    def question_reply(self, session_id: str, request_id: str,
                       answers: list[list[str]]) -> Any:
        """按 opencode v2 SDK 协议回复：answers 按问题顺序，每项为选中 label 数组。"""
        return self._data("POST",
                          f"/api/session/{session_id}/question/{request_id}/reply",
                          {"answers": answers})

    def question_reject(self, session_id: str, request_id: str) -> Any:
        return self._data("POST",
                          f"/api/session/{session_id}/question/{request_id}/reject")

    def subscribe_events(self, on_event: Any, stop_event: Any = None) -> None:
        """订阅 /api/event（SSE），逐事件回调 on_event(dict)。

        阻塞流，适合在守护线程里跑；stop_event（threading.Event）置位即断开。
        事件形如 {id, created, type, location?, data}，prompt 后依次出现
        session.inbox.enqueued / session.step.* / session.execution.* 等。
        """
        import requests

        url = f"{self.base_url}/api/event"
        headers = {"Authorization": f"Basic {self._auth}",
                   "Accept": "text/event-stream"}
        with requests.get(url, headers=headers, stream=True, timeout=None) as r:
            r.raise_for_status()
            for line in r.iter_lines(decode_unicode=True):
                if stop_event is not None and stop_event.is_set():
                    break
                if not line or not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if not payload:
                    continue
                try:
                    ev = json.loads(payload)
                except ValueError:
                    continue
                on_event(ev)
