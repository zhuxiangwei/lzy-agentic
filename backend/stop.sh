#!/usr/bin/env bash
# 停止 LZY Agentic 后端（WSL/Linux）。
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_FILE="$ROOT/backend/data/server.pid"

if [ ! -f "$PID_FILE" ]; then
  echo "未找到 PID 文件，后端可能未运行"
  exit 0
fi

PID="$(cat "$PID_FILE")"
if kill -0 "$PID" 2>/dev/null; then
  kill "$PID"
  for i in $(seq 1 20); do
    kill -0 "$PID" 2>/dev/null || break
    sleep 0.3
  done
  kill -0 "$PID" 2>/dev/null && kill -9 "$PID" 2>/dev/null
  echo "后端已停止 (PID $PID)"
else
  echo "进程不存在，清理 PID 文件"
fi
rm -f "$PID_FILE"
