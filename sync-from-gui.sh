#!/bin/bash
# 把 IPTV-API GUI 生成的最新结果同步到本仓库并推送，触发 GitHub Pages 更新。
# 用法：./sync-from-gui.sh            正常同步
#       ./sync-from-gui.sh --force    时间戳未变也强制推送
#       ./sync-from-gui.sh --dry-run  只检查不改动

set -euo pipefail

REPO_DIR="${IPTV_SITE_DIR:-/Users/joel/iptv-sync/site}"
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

# 把本地领先远端的提交推上去；失败重试 3 次。返回 0 表示已与远端一致。
push_pending(){
  cd "$REPO_DIR"
  git fetch -q origin main 2>/dev/null || true
  local ahead
  ahead=$(git rev-list --count origin/main..HEAD 2>/dev/null || echo 0)
  if [ "$ahead" -eq 0 ]; then return 0; fi
  log "有待推送提交 $ahead 个，开始推送"
  local i
  for i in 1 2 3; do
    if git push origin main >> "$LOG_FILE" 2>&1; then
      log "推送成功（$ahead 个提交）"
      return 0
    fi
    log "推送失败（第 $i 次）"
    [ "$i" -lt 3 ] && sleep $(( i * 5 ))
  done
  return 1
}

log "=== 同步开始 ==="

for f in "$SRC_M3U" "$SRC_TXT"; do
  [ -f "$f" ] || { log "缺少源文件: $f"; exit 1; }
done

# 只同步稳定版（result.*），不同步 hls/ipv4/ipv6 子目录
SRC_TIME=$(stat -f '%m' "$SRC_M3U")
SRC_SIZE=$(stat -f '%z' "$SRC_M3U")
SIG="${SRC_TIME}:${SRC_SIZE}"
if [ "$FORCE" -eq 0 ] && [ -f "$STATE_FILE" ] && [ "$(cat "$STATE_FILE")" = "$SIG" ]; then
  # 结果没变，但上次推送可能失败留下未推送提交：先补推再退
  if [ "$(git -C "$REPO_DIR" rev-list --count origin/main..HEAD 2>/dev/null || echo 0)" -gt 0 ]; then
    log "GUI 结果未变化，但存在未推送提交，补推"
    push_pending || { log "补推失败，下轮重试"; exit 1; }
  fi
  log "GUI 结果未变化（sig=${SIG}），跳过。"
  exit 0
fi

CHANNELS=$(grep -c '^#EXTINF' "$SRC_M3U" || true)
log "GUI 结果: $(stat -f '%Sm' -t '%Y-%m-%d %H:%M:%S' "$SRC_M3U") · ${CHANNELS} 频道 · $((SRC_SIZE/1024)) KB"
# GUI 实时写入期间结果为半成品，跳过等待完成
# ---- EPG 自动更新：下载 kuke31/xmlgz（上游每天约 00:22 / 10:01 两次）----
# 用 6 小时冷却代替「每天一次」：原先固定在 08:4x 抓取，正好落在两次上游更新之间，
# 结果永远只能拿到当天 00:22 那版，10:01 那版要等次日。冷冷却后 20:30/22:40 的同步能补上。
EPG_MARK="$REPO_DIR/.epg-ts"
EPG_COOLDOWN=${EPG_COOLDOWN:-21600}
EPG_LAST=$(cat "$EPG_MARK" 2>/dev/null || echo 0)
case "$EPG_LAST" in (*[!0-9]*|"") EPG_LAST=0 ;; esac
if [ "${FORCE_RUN:-0}" = "1" ] || [ $(( $(date +%s) - EPG_LAST )) -ge "$EPG_COOLDOWN" ]; then
EPG_TMP="$REPO_DIR/.epg.new.gz"
for EPG_M in "https://gh-proxy.com/https://raw.githubusercontent.com/kuke31/xmlgz/main/all.xml.gz" \
             "https://gh.catmak.name/https://raw.githubusercontent.com/kuke31/xmlgz/main/all.xml.gz"; do
  if curl -sf -m 60 "$EPG_M" -o "$EPG_TMP" && [ "$(stat -f %z "$EPG_TMP" 2>/dev/null || echo 0)" -gt 500000 ]; then
    mv "$EPG_TMP" "$REPO_DIR/epg.gz"
    log "EPG 已更新: $(gzip -dc "$REPO_DIR/epg.gz" | grep -c '<programme') 个节目"
    break
  fi
done
rm -f "$EPG_TMP"
  [ -f "$REPO_DIR/epg.gz" ] && date +%s > "$EPG_MARK"
fi

# ---- TVBox/影视仓 聚合接口自动更新 ----
# 主源：zhuzhuyule/juhe-subhub 每日自动检测拼装（docs/merged.json，一天一更）
# 备源：同仓库 GitHub 镜像；最后才退回长期停更的 noimank
TV_TMP="$REPO_DIR/.tvbox.new.json"
for TV_M in "https://ofind.cn/juhe-subhub/merged.json" \
            "https://gh-proxy.com/https://raw.githubusercontent.com/zhuzhuyule/juhe-subhub/main/docs/merged.json" \
            "https://gh.catmak.name/https://raw.githubusercontent.com/zhuzhuyule/juhe-subhub/main/docs/merged.json" \
            "https://gcore.jsdelivr.net/gh/zhuzhuyule/juhe-subhub@main/docs/merged.json" \
            "https://gh-proxy.com/https://raw.githubusercontent.com/noimank/tvbox/master/tvboxmuti.json"; do
  if curl -sf -m 30 "$TV_M" -o "$TV_TMP" && python3 -c "
import json,sys
d=json.load(open(sys.argv[1]))
assert isinstance(d.get('urls'),list) and len(d['urls'])>=5
assert all(isinstance(x,dict) and x.get('url') and x.get('name') for x in d['urls'])
" "$TV_TMP" 2>/dev/null; then
    mv "$TV_TMP" "$REPO_DIR/tvboxmuti.json"
    # 上游每次覆盖整份文件，夹杂 HTML 导航页/JPEG/404/坏 JSON。
    # 这里统一做真实质量门禁：并发实测每条 URL，只保留 HTTP 200 + 可解析 JSON +
    # 含非空 urls/sites 的线路，再注入本地已实测通过的补充线路。
    TV_FIXED=$(python3 - "$REPO_DIR/tvboxmuti.json" <<'PY'
import json, sys, re, ssl, urllib.request, urllib.parse, concurrent.futures
p = sys.argv[1]
ctx = ssl._create_unverified_context()
UA = {'User-Agent': 'Mozilla/5.0'}
d = json.load(open(p))
urls = []
for x in d['urls']:
    u = x.get('url', '')
    v = u.replace('raw.githubusercontent.com//', 'raw.githubusercontent.com/') \
         .replace('https:/raw.githubusercontent.com', 'https://raw.githubusercontent.com')
    x['url'] = v
    urls.append(x)

def enc(u):
    q = urllib.parse.urlsplit(u)
    return urllib.parse.urlunsplit((q.scheme, q.netloc.encode('idna').decode('ascii'),
                                    urllib.parse.quote(q.path, safe='/%'), q.query, q.fragment))

def parse_cfg(t):
    t = t.lstrip('\ufeff \t\r\n')
    t = '\n'.join(l for l in t.splitlines() if not l.lstrip().startswith('//'))
    for cand in (t, re.sub(r',\s*([}\]])', r'\1', t)):
        try: return json.loads(cand)
        except Exception: pass
    return None

def valid(x):
    u = x['url']
    for cu in (u, 'https://gh-proxy.com/' + u) if 'raw.githubusercontent.com' in u else (u,):
        try:
            with urllib.request.urlopen(urllib.request.Request(enc(cu), headers=UA), timeout=10, context=ctx) as r:
                if r.status != 200: continue
                b = r.read(200000)
            j = parse_cfg(b.decode('utf-8', 'replace'))
            if isinstance(j, dict) and len(j.get('urls', j.get('sites', []))) > 0:
                return True
        except Exception:
            pass
    return False

with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
    keep = list(ex.map(valid, urls))
good = [x for x, ok in zip(urls, keep) if ok]
dropped = len(urls) - len(good)

# 2026-12-30 实测通过的补充线路；上游覆盖后重新注入，避免手工精选被冲掉。
EXTRA = [
    {"name": "欧歌 #28", "url": "https://play.iptv365.org/欧歌/api.json"},
    {"name": "月光宝盒多仓 #30", "url": "https://jihulab.com/ygbh1/box/-/raw/main/dcang/dc.json"},
    {"name": "多多多仓 #31", "url": "https://jihulab.com/duomv/apps/-/raw/main/duo.json"},
    {"name": "影视仓多仓聚合 #35", "url": "https://pettryi.github.io/yingshicang/multi.json"},
    {"name": "dte2mdj多仓订阅 #36", "url": "https://raw.githubusercontent.com/dte2mdj/tvbox-ysc-config/main/output/多仓订阅.json"},
    {"name": "Lightconer多仓订阅 #38", "url": "https://raw.githubusercontent.com/Lightconer/tvbox-ysc-config/main/output/多仓订阅.json"},
    {"name": "香雅情直连 #39", "url": "https://raw.githubusercontent.com/xyq254245/xyqonlinerule/main/XYQTVBox.json"},
]
have = {x['url'] for x in good}
added = 0
for e in EXTRA:
    if e['url'] not in have:
        good.append(e); added += 1
d['urls'] = good
open(p, 'w', encoding='utf-8').write(json.dumps(d, ensure_ascii=False, indent=2) + '\n')
print(f'{dropped} {added}')
PY
)
    TV_DROPPED=$(echo "$TV_FIXED" | awk '{print $1}')
    TV_FIX_ADDED=$(echo "$TV_FIXED" | awk '{print $2}')
    [ "${TV_DROPPED:-0}" -gt 0 ] && log "TVBox: 质量门禁剔除 $TV_DROPPED 条失效/非JSON线路"
    [ "${TV_FIX_ADDED:-0}" -gt 0 ] && log "TVBox: 重新注入 $TV_FIX_ADDED 条本地实测补充线路"
    log "TVBox 接口已更新: $(python3 -c "import json;print(len(json.load(open('$REPO_DIR/tvboxmuti.json'))['urls']))") 线路 (源: $TV_M)"
    break
  fi
done
rm -f "$TV_TMP"

# ---- 影视仓真实 sites 递归抓取与去重（默认 6 小时冷却，失败不阻断主同步）----
SITES_MARK="$REPO_DIR/.tvbox-sites-ts"
SITES_COOLDOWN=${TVBOX_SITES_COOLDOWN:-21600}
SITES_LAST=$(cat "$SITES_MARK" 2>/dev/null || echo 0)
case "$SITES_LAST" in (*[!0-9]*|"") SITES_LAST=0 ;; esac
if [ "${FORCE_RUN:-0}" = "1" ] || [ $(( $(date +%s) - SITES_LAST )) -ge "$SITES_COOLDOWN" ]; then
  if python3 "$REPO_DIR/crawl-tvbox-sites.py" --dir "$REPO_DIR" >> "$LOG_FILE" 2>&1; then
    date +%s > "$SITES_MARK"
    log "TVBox 真实 sites 已抓取去重: $(python3 -c "import json;print(len(json.load(open('$REPO_DIR/tvbox-sites.json'))['sites']))") 条（精选 $(python3 -c "import json;print(len(json.load(open('$REPO_DIR/tvbox-sites-pick.json'))['sites']))") 条）"
  else
    log "TVBox sites 抓取失败，保留上次结果，不影响主同步"
  fi
  # 抓取后做一轮质量实测，剔除 HTTP/脚本失效站点
  if python3 "$REPO_DIR/test-tvbox-sites.py" --dir "$REPO_DIR" --apply \
      --workers 24 --timeout 10 >> "$LOG_FILE" 2>&1; then
    log "TVBox sites 质量实测完成: $(python3 -c "import json;print(len(json.load(open('$REPO_DIR/tvbox-sites.json'))['sites']))") 条"
  else
    log "TVBox sites 质量实测失败，保留上次结果"
  fi
fi

if grep -q '正在更新中' "$SRC_M3U"; then
  log "GUI 正在更新中（实时写入半成品），跳过本次同步。"
  exit 0
fi

if [ "$DRY" -eq 1 ]; then
  log "--dry-run：跳过写入与推送。"
  exit 0
fi

# GUI 的 EPG 地址常为内网（如 192.168.x.x），线上不可达，替换为公网 EPG。
# 如需保留原始 EPG，把 EPG_URL 设为原文地址即可。
EPG_URL="${EPG_URL:-https://gcore.jsdelivr.net/gh/joe188/iptv-sub@main/epg.gz}"
TMP_M3U="$REPO_DIR/.result.raw.m3u"
sed -E "s#x-tvg-url=\"[^\"]*\"#x-tvg-url=\"$EPG_URL\"#" "$SRC_M3U" > "$TMP_M3U"

# 高置信过滤：黑名单(自动累积) + 泛化导流特征；其余仅报告不删。
AUDIT="$REPO_DIR/audit-ads.py"
if [ -f "$AUDIT" ] && [ "${SKIP_AD_FILTER:-0}" != "1" ]; then
  AUDIT_OUT=$(python3 "$AUDIT" "$TMP_M3U" --clean 2>&1) || { log "广告筛查失败: $AUDIT_OUT"; rm -f "$TMP_M3U"; exit 1; }
  CLEAN_M3U="${TMP_M3U/.m3u/.clean.m3u}"
  if [ -f "$CLEAN_M3U" ]; then
    REMOVED=$(printf '%s' "$AUDIT_OUT" | grep -oE '移除 [0-9]+ 条' | grep -oE '[0-9]+' | head -1 || true)
    LEARNED=$(printf '%s' "$AUDIT_OUT" | grep -oE '自学习: 新增 [0-9]+ 个域名' | grep -oE '[0-9]+' | head -1 || true)
    mv "$CLEAN_M3U" "$TMP_M3U"
    log "广告过滤: 移除 ${REMOVED:-?} 条导流链接；自学习新增 ${LEARNED:-0} 个域名"
  fi
else
  log "广告过滤: 跳过（SKIP_AD_FILTER=1 或未找到 audit-ads.py）"
fi
# 分组归一化：装饰前缀分组并入标准组（影视=电影、CHC 全系按付费口径归入💰央视付费频道）
NORM="$REPO_DIR/normalize-groups.py"
if [ -f "$NORM" ]; then
  NORM_OUT=$(python3 "$NORM" "$TMP_M3U" 2>&1) || { log "分组归一化失败: $NORM_OUT"; rm -f "$TMP_M3U"; exit 1; }
  log "分组归一化: $NORM_OUT"
fi
mv "$TMP_M3U" "$REPO_DIR/result.m3u"
# txt 用同一黑名单+泛化规则过滤（逐行判定）
python3 - "$SRC_TXT" "$REPO_DIR/result.txt" "$REPO_DIR/ad-domains.txt" <<'PY'
import sys, re
src, dst, black = sys.argv[1:4]
pats = [l.strip() for l in open(black, encoding="utf-8") if l.strip() and not l.startswith("#")]
generic = [r"/huya/\d+", r"/douyu/\d+|douyu\.com/\d+", r"/yy/\d+",
           r"huyazhibo\.de5\.net/\?id=\d+|/[?&]id=\d{7,}",
           r"tv123\.cc\.cd/live\.php\?[^\s]*sig=", r"metshop\.top",
           r"^https?://[^/]*\d{6,}\.(top|xyz|cc|cd|us|ci|vip|club)/",
           r"\.mp4([?#]|$)",
           r"recording_\d{8,}|merged_1[0-9]{12,}",
           r"bdstatic\.com/.*merged_\d+",
           r"cztv(cloud)?\.com(:\d+)?/channels/lantian/channel21/"]
white = [r"(^|\.)cctv\.com$", r"(^|\.)cntv\.cn$", r"(^|\.)cgtn\.com$",
         r"\.gov\.cn$", r"\.edu\.cn$", r"\.ac\.cn$", r"\.org\.cn$"]
from urllib.parse import urlparse
import importlib.util, os
spec = importlib.util.spec_from_file_location('ng', os.path.join(os.path.dirname(dst), 'normalize-groups.py'))
ng = importlib.util.module_from_spec(spec); spec.loader.exec_module(ng)
out = []
for ln in open(src, encoding="utf-8", errors="replace"):
    m = re.search(r'https?://\S+', ln)
    if not m:
        out.append(ln); continue
    url = m.group(0)
    if ng.is_dead(url): continue
    host = urlparse(url).hostname or ""
    if any(re.search(p, host, re.I) for p in white):
        out.append(ln); continue
    if any(re.search(p, url, re.I) for p in pats) or any(re.search(p, url, re.I) for p in generic):
        continue
    out.append(ln)
open(dst, "w", encoding="utf-8").writelines(out)
PY
# 频道名规范化与 normalize-groups.py 的 NAME_ALIAS / URL_NAME_OVERRIDE 保持一致
python3 - "$REPO_DIR/result.txt" <<'PY'
import sys
p = sys.argv[1]
s = open(p, encoding="utf-8").read()
n = s.count("CHC电影,")
if n:
    s = s.replace("CHC电影,", "CHC影迷电影,")
old = "CHC影迷电影,http://113.195.172.192:1808/hls/14/index.m3u8"
new = "CHC家庭影院,http://113.195.172.192:1808/hls/14/index.m3u8"
m = s.count(old)
if m:
    s = s.replace(old, new)
if n or m:
    open(p, "w", encoding="utf-8").write(s)
    print(f"txt 频道名规范化: CHC电影->CHC影迷电影 ({n} 条), hls/14->CHC家庭影院 ({m} 条)")
PY


cd "$REPO_DIR"
git add result.m3u result.txt epg.gz tvboxmuti.json
if git diff --cached --quiet; then
  log "内容与线上一致，无需提交。"
  # 关键：内容没变 ≠ 已经推送成功。上次推送失败留下的提交必须补推
  if ! push_pending; then
    log "存在未推送提交且推送失败，本轮不标记成功"
    exit 1
  fi
  echo "$SIG" > "$STATE_FILE"
  exit 0
fi

UPDATED=$(grep -m1 -E '更新时间|正在更新中' result.m3u | sed 's/.*,//' | tr -d '\r' | head -c 40 || true)
[ -n "$UPDATED" ] || UPDATED=$(stat -f '%Sm' -t '%Y-%m-%d %H:%M:%S' "$SRC_M3U" || echo 未知)
FINAL_CHANNELS=$(grep -c '^#EXTINF' result.m3u || true)
# 去重频道数 + 文件体积一并写进 sync-info.json，页面无需再下载 200KB 的 result.m3u 即可显示全部统计
# 用 Python 做 tvg-name 去重：macOS sort -u 在不同 locale 下对 UTF-8 去重结果不稳定
UNIQUE_NAMES=$(python3 -c '
import re,sys
s=set()
for l in open("result.m3u",encoding="utf-8",errors="replace"):
    if l.startswith("#EXTINF"):
        m=re.search(r"tvg-name=\"([^\"]*)\"",l)
        if m: s.add(m.group(1))
print(len(s))
')
SIZE_KB=$(( $(stat -f '%z' result.m3u) / 1024 ))
SYNC_TIME=$(date '+%Y-%m-%d %H:%M:%S %z')
REMOVED=$((CHANNELS - FINAL_CHANNELS))
cat > "$REPO_DIR/sync-info.json" <<EOF
{
  "synced_at": "$SYNC_TIME",
  "source_updated_at": "$UPDATED",
  "channels": $FINAL_CHANNELS,
  "unique_names": $UNIQUE_NAMES,
  "size_kb": $SIZE_KB,
  "ads_removed": $REMOVED
}
EOF
git add sync-info.json
git commit -m "更新直播源列表: $UPDATED · ${FINAL_CHANNELS} 频道（过滤广告 ${CHANNELS}→${FINAL_CHANNELS}）· 同步 $(date '+%m-%d %H:%M')" >> "$LOG_FILE" 2>&1
if push_pending; then
  log "已推送。订阅地址不变，Pages 1-2 分钟后生效。"
else
  log "推送失败，提交已保留在本地，下轮自动补推"
  exit 1
fi
echo "$SIG" > "$STATE_FILE"
log "=== 同步完成 ==="
