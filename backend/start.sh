#!/usr/bin/env bash
# LZY Agentic 后端启动脚本（WSL/Linux）。
# 生成/复用 token → 自检 → 后台启动 uvicorn → 等待就绪 → 创建/更新 Windows 桌面快捷方式。
# 不直接拉起壳子：用户双击快捷方式启动；直接双击 exe 因缺少 LZY_SHELL_URL 会被拒绝。
# 关闭终端不影响后端；停止用 stop.sh 或 Shell 的「退出并停止后端」。
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATA="$ROOT/backend/data"
LOG="$DATA/server.log"
TOKEN_FILE="$DATA/token"
PID_FILE="$DATA/server.pid"
PORT="${LZY_PORT:-8765}"
HOST="${LZY_HOST:-127.0.0.1}"
SHELL_EXE="${LZY_SHELL_EXE:-C:\\lzy-agentic\\lzy-agentic.exe}"
SHORTCUT_NAME="${LZY_SHORTCUT_NAME:-LZY AGENTIC}"

mkdir -p "$DATA"

# 1) token：首次生成，之后复用；代码中无兜底值
if [ ! -s "$TOKEN_FILE" ]; then
  python3 -c "import secrets;print(secrets.token_urlsafe(24))" > "$TOKEN_FILE"
  chmod 600 "$TOKEN_FILE"
fi
TOKEN="$(cat "$TOKEN_FILE")"
URL="http://127.0.0.1:$PORT/?token=$TOKEN"

# 创建/更新 Windows 桌面快捷方式：目标为 Tauri 壳子，参数带 LZY_SHELL_URL。
# start.sh 不直接拉起壳子；凭据只经快捷方式传入。
create_shortcut() {
  local wsl_exe ps_exe ps_script win_script ok
  wsl_exe="$(wslpath -u "$SHELL_EXE" 2>/dev/null || true)"
  if [ -z "$wsl_exe" ] || [ ! -f "$wsl_exe" ]; then
    echo "未找到壳子：$SHELL_EXE（可用 LZY_SHELL_EXE 指定路径）"
    echo "后端地址：$URL"
    return 0
  fi
  ps_exe="$(command -v powershell.exe || echo /mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe)"
  ps_script="$DATA/create_shortcut.ps1"
  cat > "$ps_script" <<PSEOF
\$desktop = [Environment]::GetFolderPath('Desktop')
\$shortcut = Join-Path \$desktop '$SHORTCUT_NAME.lnk'
\$sh = New-Object -ComObject WScript.Shell
\$sc = \$sh.CreateShortcut(\$shortcut)
\$sc.TargetPath = '$SHELL_EXE'
\$sc.Arguments = 'LZY_SHELL_URL=$URL'
\$sc.WorkingDirectory = (Split-Path -Parent '$SHELL_EXE')
\$sc.IconLocation = '$SHELL_EXE,0'
\$sc.Description = 'LZY AGENTIC 控制台'
\$sc.Save()
PSEOF
  chmod 600 "$ps_script"
  win_script="$(wslpath -w "$ps_script" 2>/dev/null || true)"
  ok=1
  if [ -n "$win_script" ] && "$ps_exe" -NoProfile -ExecutionPolicy Bypass -File "$win_script" >/dev/null 2>&1; then
    ok=0
  fi
  rm -f "$ps_script"
  if [ "$ok" -eq 0 ]; then
    echo "桌面快捷方式已更新：$SHORTCUT_NAME.lnk"
    echo "请双击桌面快捷方式启动控制台（直接双击 exe 会被拒绝）。"
  else
    echo "创建快捷方式失败，请手动创建：目标 $SHELL_EXE，参数 LZY_SHELL_URL=$URL"
  fi
}

# 2) 环境自检（§9.1）：不通过则不启动服务、不开前端
echo "[自检] 检查运行环境…"
if ! python3 "$ROOT/backend/preflight.py"; then
  exit 1
fi

# 3) 已在运行则直接报告并更新快捷方式
if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "后端已在运行 (PID $(cat "$PID_FILE"))"
  echo "URL: $URL"
  create_shortcut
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
    create_shortcut
    exit 0
  fi
  sleep 0.5
done

echo "启动失败，最近日志：" >&2
tail -20 "$LOG" >&2
rm -f "$PID_FILE"
exit 1
