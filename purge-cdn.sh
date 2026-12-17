#!/bin/bash
# 推送后主动清除 jsDelivr CDN 缓存，让加速地址随仓库更新。
# jsDelivr purge API 覆盖 Cloudflare/Fastly(cdn/fastly.jsdelivr.net)，
# 但不覆盖 gcore.jsdelivr.net 独立线路（实测 purge 后 gcore 仍卡旧版）。
# 用法: purge-cdn.sh [file ...]   默认清主页用到的全部加速资源。
set -uo pipefail
REPO="joe188/iptv-sub"
FILES="${*:-result.m3u result-lite.m3u result-vod.m3u epg.gz tvboxmuti.json}"
LOG="$(cd "$(dirname "$0")" && pwd)/.sync.log"
log(){ printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$LOG"; }

ok=0; fail=0
for f in $FILES; do
  resp=$(curl -sSL --max-time 25 "https://purge.jsdelivr.net/gh/$REPO@main/$f" 2>/dev/null)
  if echo "$resp" | grep -q '"status"[[:space:]]*:[[:space:]]*"finished"'; then
    ok=$((ok+1))
  else
    fail=$((fail+1))
    log "purge 失败 $f: $(echo "$resp" | head -c 100)"
  fi
done
log "jsDelivr缓存清除: 成功 $ok / 失败 $fail"
# purge 失败不阻断同步主流程
exit 0
