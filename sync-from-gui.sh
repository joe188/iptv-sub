#!/bin/bash
# 把 IPTV-API GUI 生成的最新结果同步到本仓库并推送，触发 GitHub Pages 更新。
# 用法：./sync-from-gui.sh            正常同步
#       ./sync-from-gui.sh --force    时间戳未变也强制推送
#       ./sync-from-gui.sh --dry-run  只检查不改动

set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
GUI_OUTPUT="$HOME/Library/Application Support/IPTV-API/IPTV-API Desktop/output"
SRC_M3U="$GUI_OUTPUT/result.m3u"
SRC_TXT="$GUI_OUTPUT/result.txt"
STATE_FILE="$REPO_DIR/.sync-state"
LOG_FILE="$REPO_DIR/.sync.log"
FORCE=0
DRY=0
for arg in "$@"; do
  case "$arg" in
    --force) FORCE=1 ;;
    --dry-run) DRY=1 ;;
  esac
done

log(){ printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOG_FILE"; }

log "=== 同步开始 ==="

for f in "$SRC_M3U" "$SRC_TXT"; do
  [ -f "$f" ] || { log "缺少源文件: $f"; exit 1; }
done

# 只同步稳定版（result.*），不同步 hls/ipv4/ipv6 子目录
SRC_TIME=$(stat -f '%m' "$SRC_M3U")
SRC_SIZE=$(stat -f '%z' "$SRC_M3U")
SIG="${SRC_TIME}:${SRC_SIZE}"
if [ "$FORCE" -eq 0 ] && [ -f "$STATE_FILE" ] && [ "$(cat "$STATE_FILE")" = "$SIG" ]; then
  log "GUI 结果未变化（sig=$SIG），跳过。"
  exit 0
fi

CHANNELS=$(grep -c '^#EXTINF' "$SRC_M3U" || true)
log "GUI 结果: $(stat -f '%Sm' -t '%Y-%m-%d %H:%M:%S' "$SRC_M3U") · ${CHANNELS} 频道 · $((SRC_SIZE/1024)) KB"

if [ "$DRY" -eq 1 ]; then
  log "--dry-run：跳过写入与推送。"
  exit 0
fi

# GUI 的 EPG 地址常为内网（如 192.168.x.x），线上不可达，替换为公网 EPG。
# 如需保留原始 EPG，把 EPG_URL 设为原文地址即可。
EPG_URL="${EPG_URL:-https://guovin.github.io/iptv-api/epg.gz}"
sed -E "s#x-tvg-url=\"[^\"]*\"#x-tvg-url=\"$EPG_URL\"#" "$SRC_M3U" > "$REPO_DIR/result.m3u"
cp "$SRC_TXT" "$REPO_DIR/result.txt"

cd "$REPO_DIR"
git add result.m3u result.txt
if git diff --cached --quiet; then
  log "内容与线上一致，无需提交。"
  echo "$SIG" > "$STATE_FILE"
  exit 0
fi

UPDATED=$(grep -m1 '更新时间' result.m3u | sed 's/.*,//' | tr -d '\r' | head -c 40)
git commit -m "更新直播源列表: $UPDATED · ${CHANNELS} 频道" >> "$LOG_FILE" 2>&1
git push origin main >> "$LOG_FILE" 2>&1
echo "$SIG" > "$STATE_FILE"
log "已推送。订阅地址不变，Pages 1-2 分钟后生效。"
log "=== 同步完成 ==="
