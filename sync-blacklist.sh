#!/bin/bash
# 把仓库实测规则同步到 IPTV-API GUI 的黑名单（blacklist.txt 为纯关键字子串匹配，非正则）。
# 规则来源：
#   1) ad-domains.txt（广告/导流自学习域名）
#   2) normalize-groups.py 的 DEAD_PATTERNS（实测死链/冻结流/错配）
# 正则转义会还原为明文关键字（\. -> .），(?:A|B) 展开为多条，避免 GUI 按字面匹配失效。
# 用法：./sync-blacklist.sh [--force]   默认 7 天冷却；--force 立即同步
set -uo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR" || exit 0
LOG="$DIR/.sync.log"
GUI_CFG="/Users/joel/Library/Application Support/IPTV-API/IPTV-API Desktop/config"
DST="$GUI_CFG/blacklist.txt"
log(){ printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$LOG"; }

[ -f "$DST" ] || exit 0

MARK="$DIR/.blacklist-ts"; COOL=604800
LAST=$(cat "$MARK" 2>/dev/null || echo 0)
case "$LAST" in (*[!0-9]*|"") LAST=0 ;; esac
if [ "${1:-}" != "--force" ] && [ $(( $(date +%s) - LAST )) -lt "$COOL" ]; then
  exit 0
fi

NEW=$(python3 - "$DIR" "$DST" <<'PY'
import os, re, sys, importlib.util
d, dst = sys.argv[1:3]
spec = importlib.util.spec_from_file_location('ng', os.path.join(d, 'normalize-groups.py'))
ng = importlib.util.module_from_spec(spec); spec.loader.exec_module(ng)

def plain(p):
    """把仓库正则还原为 GUI 可识别的纯文本关键字。"""
    m = re.search(r'\(\?:([^)]+)\)', p)
    if m:
        return [re.sub(r'\\(.)', r'\1', p[:m.start()] + alt + p[m.end():])
                for alt in m.group(1).split('|')]
    return [re.sub(r'\\(.)', r'\1', p)]

cands = []
for ln in open(os.path.join(d, 'ad-domains.txt'), encoding='utf-8'):
    s = ln.strip()
    if s and not s.startswith('#'): cands.append(s)
for p in ng.DEAD_PATTERNS: cands += plain(p)
# 额外明文冻结/错配关键字（来自 audit-ads.py GENERIC_AD 中的字面量规则）
cands += [
    '36.110.54.118:866/hls/4/',
    'bp-resource-dfl.bestv.cn/155/3/',
    'cztvcloud.com/channels/lantian/channel21/',
    'cztv.com/channels/lantian/channel21/',
]
existing = set()
for ln in open(dst, encoding='utf-8'):
    s = ln.strip()
    if s and not s.startswith('#'): existing.add(s)
for k in dict.fromkeys(cands):
    if k and k not in existing: print(k)
PY
)
[ -z "$NEW" ] && { date +%s > "$MARK"; exit 0; }

COUNT=$(echo "$NEW" | wc -l | tr -d ' ')
{
  echo ""
  echo "# === $(date '+%Y-%m-%d') 仓库规则同步（广告域名 + 实测死链/冻结流，明文关键字）==="
  echo "$NEW"
} >> "$DST"
date +%s > "$MARK"
log "GUI 黑名单同步: 新增 $COUNT 条实测关键字 -> blacklist.txt"
exit 0
