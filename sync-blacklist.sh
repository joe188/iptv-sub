#!/bin/bash
# 借鉴 CCSH/IPTV whitelist-blacklist.yml：每周把实测广告域名库同步到 GUI 黑名单。
# ad-domains.txt 由 audit-ads.py 自学习累积；本脚本把新增域名灌入 iptv-api blacklist.txt。
# 挂在 watch-push.sh，7 天冷却；新增才写文件并推送，无新增静默退出。
set -uo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR" || exit 0
LOG="$DIR/.sync.log"
GUI_CFG="/Users/joel/Library/Application Support/IPTV-API/IPTV-API Desktop/config"
SRC="$DIR/ad-domains.txt"
DST="$GUI_CFG/blacklist.txt"
log(){ printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$LOG"; }

[ -f "$SRC" ] && [ -f "$DST" ] || exit 0

# 周冷却：7 天内不重复同步（CCSH 是每周五，这里用滚动 7 天）
MARK="$DIR/.blacklist-ts"; COOL=604800
LAST=$(cat "$MARK" 2>/dev/null || echo 0)
case "$LAST" in (*[!0-9]*|"") LAST=0 ;; esac
[ $(( $(date +%s) - LAST )) -lt "$COOL" ] && exit 0

# 抽取生效域名（去注释/空行），与 GUI 黑名单比对，找出新增
NEW=$(comm -23 \
  <(grep -vE '^\s*(#|$)' "$SRC" | sort -u) \
  <(grep -vE '^\s*(#|$|\[)' "$DST" | sort -u))
[ -z "$NEW" ] && { date +%s > "$MARK"; exit 0; }

COUNT=$(echo "$NEW" | wc -l | tr -d ' ')
{
  echo ""
  echo "# === $(date '+%Y-%m-%d') 实测域名自动同步（audit-ads 自学习）==="
  echo "$NEW"
} >> "$DST"
date +%s > "$MARK"
log "黑名单周同步: 新增 $COUNT 条实测域名 -> blacklist.txt"

# GUI 配置不在 Pages 仓库，无需 git push；仅记录。
exit 0
