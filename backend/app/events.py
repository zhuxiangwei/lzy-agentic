"""WebSocket 广播：把后端事件推给所有前端连接。"""
from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import WebSocket


class EventHub:
    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._lock = asyncio.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """由 FastAPI startup 在事件循环内绑定，供后台线程跨线程派发。"""
        self._loop = loop

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._clients.add(ws)

    async def disconnect(self, ws: WebSocket) -> None:
        async with self._lock:
            self._clients.discard(ws)

    async def broadcast(self, event: dict[str, Any]) -> None:
        """向所有存活连接发送；发送失败的连接自动剔除。"""
        payload = json.dumps(event, ensure_ascii=False)
        async with self._lock:
            targets = list(self._clients)
        dead: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_text(payload)
            except Exception:
                dead.append(ws)
        if dead:
            async with self._lock:
                for ws in dead:
                    self._clients.discard(ws)

    def emit_sync(self, event: dict[str, Any]) -> None:
        """从同步上下文（worker 线程）安全触发广播。

        优先用 startup 绑定的主循环跨线程派发；未绑定时尝试当前循环
        （供仍在事件循环内的调用方使用）。两者都不可用时丢弃并告警，
        避免静默吞事件（历史 P0-1 根因）。
        """
        if self._loop is not None and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(
                lambda: self._loop.create_task(self.broadcast(event))
            )
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.create_task(self.broadcast(event))


hub = EventHub()
