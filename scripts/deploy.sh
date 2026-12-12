#!/usr/bin/env bash
# 部署：把本仓库的 backend/web 同步到 WSL 运行目录，并（可选）重启服务。
#
# 用法：
#   scripts/deploy.sh              # 同步 + 重启服务
#   scripts/deploy.sh --no-restart # 只同步，不动服务
#   scripts/deploy.sh --rollback   # 回滚到最近一次备份
#   scripts/deploy.sh --shell      # 同时重新构建并部署 Windows 壳子
#
# 设计要点：
# - 只同步代码（backend/app、backend 根脚本、web），从不覆盖 backend/data 运行时数据。
# - 同步前自动备份到 <目标>-backup-<时间戳>，失败可回滚。
# - 同步后逐文件校验 md5，不一致即报错退出。
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET="${LZY_DEPLOY_DIR:-/home/zxw/lzy-agentic}"
SHELL_DST="${LZY_SHELL_DIR:-/c/lzy-agentic}"
DO_RESTART=1
DO_SHELL=0
DO_ROLLBACK=0

for arg in "$@"; do
  case "$arg" in
    --no-restart) DO_RESTART=0 ;;
    --shell)      DO_SHELL=1 ;;
    --rollback)   DO_ROLLBACK=1 ;;
    -h|--help)    sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "未知参数：$arg" >&2; exit 2 ;;
  esac
done

log() { printf '%s\n' "$*"; }
die() { printf '错误：%s\n' "$*" >&2; exit 1; }

# ── 回滚 ──
if [ "$DO_ROLLBACK" = 1 ]; then
  latest="$(ls -dt "$TARGET"-backup-* 2>/dev/null | head -1)"
  [ -n "$latest" ] || die "找不到任何备份（$TARGET-backup-*）"
  log "回滚自：$latest"
  bash "$TARGET/backend/stop.sh" >/dev/null 2>&1 || true
  rm -rf "$TARGET/backend/app" "$TARGET/web"
  cp -r "$latest/app"   "$TARGET/backend/app"
  cp -r "$latest/web"   "$TARGET/web"
  cp -f "$latest/start.sh" "$TARGET/backend/start.sh"
  cp -f "$latest/stop.sh"  "$TARGET/backend/stop.sh"
  chmod +x "$TARGET/backend/start.sh" "$TARGET/backend/stop.sh"
  log "回滚完成"
  [ "$DO_RESTART" = 1 ] && bash "$TARGET/backend/start.sh"
  exit 0
fi

[ -d "$ROOT/backend/app" ] || die "源目录不存在：$ROOT/backend/app"
mkdir -p "$TARGET/backend/app" "$TARGET/web"

# ── 1) 停服务（覆盖运行中的 .py 会带来半新半旧状态） ──
if [ -f "$TARGET/backend/stop.sh" ]; then
  log "停止服务…"
  bash "$TARGET/backend/stop.sh" >/dev/null 2>&1 || true
fi

# ── 2) 备份 ──
BK="$TARGET-backup-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$BK"
[ -d "$TARGET/backend/app" ] && cp -r "$TARGET/backend/app" "$BK/app"
[ -d "$TARGET/web" ]          && cp -r "$TARGET/web"          "$BK/web"
[ -f "$TARGET/backend/start.sh" ] && cp -f "$TARGET/backend/start.sh" "$BK/start.sh"
[ -f "$TARGET/backend/stop.sh" ]  && cp -f "$TARGET/backend/stop.sh"  "$BK/stop.sh"
log "已备份：$BK"

# ── 3) 同步代码（data/ 从不触碰） ──
log "同步 backend/app …"
cp -f "$ROOT"/backend/app/*.py "$TARGET/backend/app/"
for f in preflight.py start.sh stop.sh; do
  [ -f "$ROOT/backend/$f" ] && cp -f "$ROOT/backend/$f" "$TARGET/backend/$f"
done
chmod +x "$TARGET/backend/start.sh" "$TARGET/backend/stop.sh" 2>/dev/null || true
[ -f "$TARGET/backend/preflight.py" ] && chmod +x "$TARGET/backend/preflight.py"

log "同步 web …"
cp -f "$ROOT"/web/app.js "$ROOT"/web/index.html "$ROOT"/web/styles.css "$TARGET/web/"
[ -d "$ROOT/web/assets" ] && { mkdir -p "$TARGET/web/assets"; cp -rf "$ROOT"/web/assets/. "$TARGET/web/assets/"; }
# 前端第三方库（本地 vendor 单文件，零构建）
[ -d "$ROOT/web/vendor" ] && { mkdir -p "$TARGET/web/vendor"; cp -rf "$ROOT"/web/vendor/. "$TARGET/web/vendor/"; }

rm -rf "$TARGET/backend/app/__pycache__" "$TARGET/backend/__pycache__"

# ── 4) 校验 ──
log "校验同步结果 …"
bad=0
for f in backend/app/pipeline.py backend/app/main.py backend/app/tasks.py \
         backend/preflight.py backend/start.sh web/app.js web/styles.css web/index.html; do
  a="$(md5sum "$ROOT/$f" 2>/dev/null | cut -d' ' -f1)"
  b="$(md5sum "$TARGET/$f" 2>/dev/null | cut -d' ' -f1)"
  if [ "$a" != "$b" ]; then log "  ✗ $f"; bad=1; else log "  ✓ $f"; fi
done
[ "$bad" = 0 ] || die "存在文件不一致，已中止（备份在 $BK）"

# 模块数量一致性
src_n=$(ls "$ROOT"/backend/app/*.py 2>/dev/null | wc -l)
dst_n=$(ls "$TARGET"/backend/app/*.py 2>/dev/null | wc -l)
[ "$src_n" = "$dst_n" ] || die "模块数量不一致（源 $src_n / 目标 $dst_n）"
log "同步完成：$src_n 个后端模块"

# ── 5) 可选：构建并部署壳子 ──
if [ "$DO_SHELL" = 1 ]; then
  log "构建 Windows 壳子…"
  ( cd "$ROOT/gui" && npm run build 2>&1 | tail -5 ) || die "壳子构建失败"
  EXE="$ROOT/gui/src-tauri/target/release/lzy-agentic-shell.exe"
  [ -f "$EXE" ] || die "未找到构建产物：$EXE"
  mkdir -p "$SHELL_DST"
  cp -f "$EXE" "$SHELL_DST/lzy-agentic.exe"
  log "壳子已部署：$SHELL_DST/lzy-agentic.exe"
fi

# ── 6) 重启 ──
if [ "$DO_RESTART" = 1 ]; then
  log "启动服务…"
  bash "$TARGET/backend/start.sh"
else
  log "未重启（--no-restart）"
fi
