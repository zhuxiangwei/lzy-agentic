#!/usr/bin/env bash
# 迁移 opencode 1.19.6 -> v2，旧数据整体移入备份目录
set -euo pipefail

H=/home/zxw
B="$H/opencode-backup-20261202"
V="${1:-2.4.3}"

echo "== 1. 检查是否有运行中的实例 =="
pgrep -af "/\.opencode/bin/opencode" || echo "none running"

echo "== 2. 备份：整体移走配置与数据 =="
mkdir -p "$B"
if [ -d "$H/.config/opencode" ] && [ ! -d "$B/config" ]; then
  mv "$H/.config/opencode" "$B/config"
  echo "moved  config"
fi
if [ -d "$H/.local/share/opencode" ] && [ ! -d "$B/data" ]; then
  mv "$H/.local/share/opencode" "$B/data"
  echo "moved  data"
fi
if [ -f "$H/.opencode/bin/opencode" ] && [ ! -f "$B/opencode-1.19.6" ]; then
  cp "$H/.opencode/bin/opencode" "$B/opencode-1.19.6"
  echo "saved  binary 1.19.6"
fi
echo "-- backup content --"
du -sh "$B"/* 2>/dev/null | sort -h

echo "== 3. 下载 v$V =="
mkdir -p /tmp/oc2
cd /tmp/oc2
if [ ! -f opencode.tar.gz ]; then
  curl -fL --retry 3 --connect-timeout 20 -o opencode.tar.gz \
    "https://github.com/anomalyco/opencode/releases/download/v$V/opencode-linux-x64.tar.gz"
fi
ls -lh opencode.tar.gz

echo "== 4. 解压并查看结构 =="
tar xzf opencode.tar.gz
find /tmp/oc2 -maxdepth 3 -type f | head -20
