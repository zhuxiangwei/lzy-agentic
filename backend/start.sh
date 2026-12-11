#!/usr/bin/env bash
# LZY Agentic 后端启动脚本（WSL/Linux）。
# 生成/复用 token → 后台启动 uvicorn → 等待就绪 → 拉起 Windows 壳子（带 token）并输出访问地址。
# 关闭终端不影响后端；停止用 stop.sh 或 kill 记录的 PID。
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATA="$ROOT/backend/data"
LOG="$DATA/server.log"
TOKEN_FILE="$DATA/token"
PID_FILE="$DATA/server.pid"
PORT="${LZY_PORT:-8765}"
HOST="${LZY_HOST:-127.0.0.1}"
SHELL_EXE="${LZY_SHELL_EXE:-C:\\lzy-agentic\\LZY Agentic.exe}"

mkdir -p "$DATA"

# 1) token：首次生成，之后复用
if [ ! -s "$TOKEN_FILE" ]; then
  python3 -c "import secrets;print(secrets.token_urlsafe(24))" > "$TOKEN_FILE"
  chmod 600 "$TOKEN_FILE"
fi
TOKEN="$(cat "$TOKEN_FILE")"
URL="http://127.0.0.1:$PORT/?token=$TOKEN"

# 拉起 Windows 壳子：WSL 里的 export 传不进 Windows 进程，
# 必须在 Windows 侧（powershell）设好 LZY_SHELL_URL 再启动，壳子据此加载带 token 的页面。
launch_shell() {
  local wsl_exe
  wsl_exe="$(wslpath -u "$SHELL_EXE" 2>/dev/null || true)"
  if [ -z "$wsl_exe" ] || [ ! -f "$wsl_exe" ]; then
    echo "未找到壳子：$SHELL_EXE（可用 LZY_SHELL_EXE 指定路径）"
    echo "请在浏览器打开：$URL"
    return 0
  fi
  # wsl.conf 可能设 appendWindowsPath=false，PATH 里没有 powershell.exe 时退回完整路径
  local ps_exe
  ps_exe="$(command -v powershell.exe || echo /mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe)"
  # Tauri 单实例：旧进程存活时新进程只唤醒旧窗口、不重载页面；先杀旧壳保证加载新版本
  "$ps_exe" -NoProfile -Command "taskkill /F /IM 'LZY Agentic.exe'" >/dev/null 2>&1 || true
  if "$ps_exe" -NoProfile -Command "\$env:LZY_SHELL_URL='$URL'; Start-Process -FilePath '$SHELL_EXE'" >/dev/null 2>&1; then
    echo "已拉起壳子：$SHELL_EXE"
  else
    echo "拉起壳子失败，请在浏览器打开：$URL"
  fi
}

# 2) 环境自检（§9.1）：不通过则不启动服务、不开前端
echo "[自检] 检查运行环境…"
if ! python3 "$ROOT/backend/preflight.py"; then
  exit 1
fi
# 3) 已在运行则直接报告并拉起壳子
if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "后端已在运行 (PID $(cat "$PID_FILE"))"
  echo "URL: $URL"
  launch_shell
  exit 0
fi

# 4) 后台启动（脱离终端）
export LZY_TOKEN="$TOKEN" LZY_PORT="$PORT" LZY_HOST="$HOST"
cd "$ROOT"
nohup python3 -m uvicorn backend.app.main:app --host "$HOST" --port "$PORT" \
  >> "$LOG" 2>&1 &
echo $! > "$PID_FILE"

# 5) 等待就绪（最多 15s）
for i in $(seq 1 30); do
  code=$(curl -s -o /dev/null -w '%{http_code}' -m 1 "http://$HOST:$PORT/api/health?token=$TOKEN" 2>/dev/null)
  if [ "$code" = "200" ]; then
    echo "后端已就绪 (PID $(cat "$PID_FILE"))"
    echo "URL: $URL"
    launch_shell
    exit 0
  fi
  sleep 0.5
done

echo "启动失败，最近日志：" >&2
tail -20 "$LOG" >&2
rm -f "$PID_FILE"
exit 1
