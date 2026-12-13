#!/bin/bash
# 刷新 LX Music 音源清单：上游目录增删时更新 music.json 并推送。
# 挂在 watch-push.sh 顶部，每 15 分钟跑一次；无变更不提交。
set -uo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR" || exit 0
LOG="$DIR/.sync.log"
log(){ printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$LOG"; }

# 冷却：2 小时内不重复请求上游 API（GitHub API 限流 60/h）
MARK="$DIR/.music-ts"; COOL=7200
LAST=$(cat "$MARK" 2>/dev/null || echo 0)
case "$LAST" in (*[!0-9]*|"") LAST=0 ;; esac
[ $(( $(date +%s) - LAST )) -lt "$COOL" ] && exit 0

OUT=$(python3 "$DIR/refresh-music.py" "$DIR/music.json" 2>&1)
RC=$?
date +%s > "$MARK"
if [ "$RC" -ne 0 ]; then
  log "音乐源刷新失败: $OUT"
  exit 0   # 失败不阻断后续同步
fi
log "$OUT"

# 无变更或 dry 场景直接退出
if echo "$OUT" | grep -q '变更 0$'; then exit 0; fi

git add music.json
if git diff --cached --quiet; then exit 0; fi
git commit -m "更新 LX Music 音源清单: $(echo "$OUT" | sed 's/^\[music\] //')" >> "$LOG" 2>&1
for i in 1 2 3; do
  if git push origin main >> "$LOG" 2>&1; then
    log "音乐源清单已推送"; break
  fi
  log "音乐源推送失败(第$i次)"
  [ "$i" -lt 3 ] && sleep $((i*5))
done
