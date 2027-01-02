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

# ---- 清理 GUI epg.txt 中的已知失效源（失效源反复重试会卡死整个抓取）----
# 2026-12-16：s.102031.xyz 超时(HTTP 000)，曾导致抓取卡死 45 分钟。
GUI_EPG_CFG="$GUI_OUTPUT/../config/epg.txt"
if [ -f "$GUI_EPG_CFG" ]; then
  DEAD_EPG=(
    's.102031.xyz/xml/'
  )
  EPG_CHANGED=0
  for pat in "${DEAD_EPG[@]}"; do
    if grep -q "$pat" "$GUI_EPG_CFG"; then
      grep -v "$pat" "$GUI_EPG_CFG" > "$GUI_EPG_CFG.tmp" && mv "$GUI_EPG_CFG.tmp" "$GUI_EPG_CFG"
      EPG_CHANGED=1
      log "GUI EPG: 清理失效源 $pat"
    fi
  done
fi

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
    # 上游偶发把 raw.githubusercontent.com 写成 // 或 https:/ ，本地镜像顺手修正
    TV_FIXED=$(python3 - "$REPO_DIR/tvboxmuti.json" <<'PY'
import json, sys
p = sys.argv[1]
d = json.load(open(p))
n = 0
for x in d['urls']:
    u = x.get('url', '')
    v = u.replace('raw.githubusercontent.com//', 'raw.githubusercontent.com/') \
         .replace('https:/raw.githubusercontent.com', 'https://raw.githubusercontent.com')
    if v != u:
        x['url'] = v
        n += 1
# 上游每次覆盖整份文件，这里把本地验证过的补充线路重新注入，避免手加的源被冲掉。
# 2026-12-13 实测有效：欧歌(真TVBox JSON)、Lightconer 多仓订阅、月光宝盒、多多duo。
EXTRA = [
    {"name": "欧歌 #28", "url": "https://play.iptv365.org/欧歌/api.json"},
    {"name": "Lightconer多仓 #29", "url": "https://gh.catmak.name/https://raw.githubusercontent.com/Lightconer/tvbox-ysc-config/main/output/多仓订阅.json"},
    {"name": "月光宝盒多仓 #30", "url": "https://jihulab.com/ygbh1/box/-/raw/main/dcang/dc.json"},
    {"name": "多多多仓 #31", "url": "https://jihulab.com/duomv/apps/-/raw/main/duo.json"},
    {"name": "Inliang自建 #32", "url": "https://gh.catmak.name/https://raw.githubusercontent.com/Inliang/tvbox/main/zijian.json"},
    # 2026-12-31 新增实测可用源（上游聚合列表覆盖后仍保留）
    {"name": "jovian多仓聚合(20源)", "url": "https://raw.githubusercontent.com/jovian-zhibai/tvbox-sync-config/main/output/multi.json"},
    {"name": "ReneT3单仓聚合", "url": "https://cdn.jsdelivr.net/gh/ReneT3/tvbox-ysc-config@main/output/%E5%8D%95%E4%BB%93%E8%81%9A%E5%90%88.json"},
    {"name": "小鱼", "url": "https://6800.kstore.vip/fish.json"},
    {"name": "tmoom xh", "url": "https://raw.githubusercontent.com/tmoom/xh/main/t.json"},
    {"name": "jigedos", "url": "https://raw.githubusercontent.com/jigedos/1024/master/jsm.json"},
    {"name": "极简单仓", "url": "https://jihulab.com/tvbox4431737/tvbox/-/raw/main/tv.json"},
    {"name": "mdxgh", "url": "https://jihulab.com/mdxgh/mdxgh/-/raw/main/md.json"},
    {"name": "jiusanzhou", "url": "https://cdn.jsdelivr.net/gh/jiusanzhou/tvbox@main/tvbox.json"},
    {"name": "小盒子多仓jihulab", "url": "https://jihulab.com/z-blog/xh2/-/raw/main/t3.json"},
    # 2027-01-02 品牌源直连被反爬/超时时的 jovian 缓存镜像（实测 sites 非空）
    {"name": "饭太硬(镜像)", "url": "https://raw.githubusercontent.com/jovian-zhibai/tvbox-sync-config/main/output/fantaiying.json"},
    {"name": "肥猫(镜像)", "url": "https://raw.githubusercontent.com/jovian-zhibai/tvbox-sync-config/main/output/feimao.json"},
    {"name": "王二小(镜像)", "url": "https://raw.githubusercontent.com/jovian-zhibai/tvbox-sync-config/main/output/wangerxiao.json"},
    {"name": "老刘备(镜像)", "url": "https://raw.githubusercontent.com/jovian-zhibai/tvbox-sync-config/main/output/laoliubei.json"},
    {"name": "小马(镜像)", "url": "https://raw.githubusercontent.com/jovian-zhibai/tvbox-sync-config/main/output/xiaoma.json"},
    {"name": "刺桐娱乐(镜像)", "url": "https://raw.githubusercontent.com/jovian-zhibai/tvbox-sync-config/main/output/citong.json"},
    {"name": "ttkx(镜像)", "url": "https://raw.githubusercontent.com/jovian-zhibai/tvbox-sync-config/main/output/ttkx.json"},
    {"name": "jundie(镜像)", "url": "https://raw.githubusercontent.com/jovian-zhibai/tvbox-sync-config/main/output/jundie_yosakoi.json"},
    {"name": "何诚茶锈(镜像)", "url": "https://raw.githubusercontent.com/jovian-zhibai/tvbox-sync-config/main/output/hccx.json"},
    {"name": "noimank(镜像)", "url": "https://raw.githubusercontent.com/jovian-zhibai/tvbox-sync-config/main/output/noimank.json"},
]
have = {x.get('url') for x in d['urls']}
added = 0
for e in EXTRA:
    if e['url'] not in have:
        d['urls'].append(e); added += 1
if added or n:
    open(p, 'w', encoding='utf-8').write(json.dumps(d, ensure_ascii=False, indent=2) + '\n')
print(f'{n} {added}')
PY
)
    TV_FIX_SLASH=$(echo "$TV_FIXED" | awk '{print $1}')
    TV_FIX_ADDED=$(echo "$TV_FIXED" | awk '{print $2}')
    [ "${TV_FIX_SLASH:-0}" -gt 0 ] && log "TVBox: 修正 $TV_FIX_SLASH 条上游 URL 斜杠笔误"
    [ "${TV_FIX_ADDED:-0}" -gt 0 ] && log "TVBox: 重新注入 $TV_FIX_ADDED 条本地补充线路"
    log "TVBox 接口已更新: $(python3 -c "import json;print(len(json.load(open('$REPO_DIR/tvboxmuti.json'))['urls']))") 线路 (源: $TV_M)"
    break
  fi
done
rm -f "$TV_TMP"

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
# 点播专用清单：在归一化剔除点播组之前，先抽取剧场/动画/游戏组单独成 result-vod.m3u。
# 直播列表保持干净，想看点播的用户可单独订阅此文件。
GEN_VOD="$REPO_DIR/gen-vod.py"
if [ -f "$GEN_VOD" ]; then
  VOD_OUT=$(python3 "$GEN_VOD" "$TMP_M3U" "$REPO_DIR/result-vod.m3u" 2>&1) || { log "点播清单生成失败: $VOD_OUT"; }
  log "点播清单: $VOD_OUT"
fi
# 分组归一化：装饰前缀分组并入标准组（影视=电影、CHC 全系归入电影频道）
NORM="$REPO_DIR/normalize-groups.py"
if [ -f "$NORM" ]; then
  NORM_OUT=$(python3 "$NORM" "$TMP_M3U" 2>&1) || { log "分组归一化失败: $NORM_OUT"; rm -f "$TMP_M3U"; exit 1; }
  log "分组归一化: $NORM_OUT"
fi
# 本地二次速度过滤：GUI 的 min_speed=0.5 偏松，本地按 1.0 MiB/s 再筛一遍。
# 放在归一化后：频道名统一后再按频道保底，避免 CCTV-5+ 这类归并后才暴露的慢线残留（幂等）。
# 读 GUI 测速日志建 URL→速度映射；无测速记录的本地补充源保留；全慢频道保最快 1 条。
SPEED_LOG="$GUI_OUTPUT/log/result.jsonl"
FILTER_SPEED="$REPO_DIR/filter-speed.py"
MIN_SPEED="${MIN_SPEED:-0.6}"
if [ -f "$FILTER_SPEED" ] && [ -f "$SPEED_LOG" ] && [ "${SKIP_SPEED_FILTER:-0}" != "1" ]; then
  SPEED_OUT=$(python3 "$FILTER_SPEED" "$TMP_M3U" "$SPEED_LOG" --min "$MIN_SPEED" 2>&1) \
    || { log "速度过滤失败: $SPEED_OUT"; rm -f "$TMP_M3U"; exit 1; }
  log "二次速度过滤: $SPEED_OUT"
else
  log "二次速度过滤: 跳过（MIN_SPEED=1.0，日志缺失或 SKIP_SPEED_FILTER=1）"
fi
mv "$TMP_M3U" "$REPO_DIR/result.m3u"
# 精简版：剔除县级地方台，给 FreeBox 等客户端用（加载快）
GEN_LITE="$REPO_DIR/gen-lite.py"
if [ -f "$GEN_LITE" ]; then
  LITE_OUT=$(python3 "$GEN_LITE" "$REPO_DIR/result.m3u" "$REPO_DIR/result-lite.m3u" 2>&1) \
    || { log "精简版生成失败: $LITE_OUT"; exit 1; }
  log "精简版: $LITE_OUT"
fi

# ---- 影视仓真实 sites 抓取/去重/质量实测（默认 6 小时冷却，失败不阻断主同步）----
SITES_MARK="$REPO_DIR/.tvbox-sites-ts"
SITES_COOLDOWN=${TVBOX_SITES_COOLDOWN:-21600}
SITES_LAST=$(cat "$SITES_MARK" 2>/dev/null || echo 0)
case "$SITES_LAST" in (*[!0-9]*|"") SITES_LAST=0 ;; esac
if [ "${FORCE_RUN:-0}" = "1" ] || [ $(( $(date +%s) - SITES_LAST )) -ge "$SITES_COOLDOWN" ]; then
  if python3 "$REPO_DIR/crawl-tvbox-sites.py" --dir "$REPO_DIR" --merge-prev >> "$LOG_FILE" 2>&1; then
    date +%s > "$SITES_MARK"
    log "影视仓 sites 抓取: $(python3 -c "import json;print(len(json.load(open('$REPO_DIR/tvbox-sites.json'))['sites']))") 条（精选 $(python3 -c "import json;print(len(json.load(open('$REPO_DIR/tvbox-sites-pick.json'))['sites']))") 条）"
    if python3 "$REPO_DIR/test-tvbox-sites.py" --dir "$REPO_DIR" --retest-fail --apply --workers 24 --timeout 12 >> "$LOG_FILE" 2>&1; then
      log "影视仓 sites 质量实测: 剩余 $(python3 -c "import json;print(len(json.load(open('$REPO_DIR/tvbox-sites.json'))['sites']))") 条"
    else
      log "影视仓 sites 质量实测失败，保留上次结果"
    fi
    # 页面实测过滤：逐站请求列表/详情页，剔除空页/网盘/登录付费/官方平台页
    if [ -f "$REPO_DIR/page-filter.py" ] && python3 "$REPO_DIR/page-filter.py" --dir "$REPO_DIR" --apply --only-playable --workers 24 --timeout 10 >> "$LOG_FILE" 2>&1; then
      log "影视仓 sites 页面实测: 剩余 $(python3 -c "import json;print(len(json.load(open('$REPO_DIR/tvbox-sites.json'))['sites']))") 条"
    else
      log "影视仓 sites 页面实测失败，保留上次结果"
    fi
  else
    log "影视仓 sites 抓取失败，保留上次结果，不影响主同步"
  fi
fi

# ---- 直播备用线路（公开源同名频道实测可播线路，默认 12 小时冷却）----
LIVE_MARK="$REPO_DIR/.live-backup-ts"
LIVE_COOLDOWN=${LIVE_BACKUP_COOLDOWN:-43200}
LIVE_LAST=$(cat "$LIVE_MARK" 2>/dev/null || echo 0)
case "$LIVE_LAST" in (*[!0-9]*|"") LIVE_LAST=0 ;; esac
if [ -f "$REPO_DIR/gen-live-backup.py" ] && { [ "${FORCE_RUN:-0}" = "1" ] || [ ! -f "$REPO_DIR/live-backup.m3u" ] || [ $(( $(date +%s) - LIVE_LAST )) -ge "$LIVE_COOLDOWN" ]; }; then
  if LIVE_OUT=$(python3 "$REPO_DIR/gen-live-backup.py" --dir "$REPO_DIR" --workers 64 --timeout 6 --per-channel 4 2>&1); then
    date +%s > "$LIVE_MARK"
    log "直播备用线路: $(printf '%s' "$LIVE_OUT" | tail -1)"
  else
    log "直播备用线路生成失败，保留上次结果"
  fi
fi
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
out = []
for ln in open(src, encoding="utf-8", errors="replace"):
    m = re.search(r'https?://\S+', ln)
    if not m:
        out.append(ln); continue
    url = m.group(0)
    host = urlparse(url).hostname or ""
    if any(re.search(p, host, re.I) for p in white):
        out.append(ln); continue
    if any(re.search(p, url, re.I) for p in pats) or any(re.search(p, url, re.I) for p in generic):
        continue
    out.append(ln)
open(dst, "w", encoding="utf-8").writelines(out)
PY
# txt 列表同步做二次速度过滤，保持与 m3u 一致
if [ -f "$FILTER_SPEED" ] && [ -f "$SPEED_LOG" ] && [ "${SKIP_SPEED_FILTER:-0}" != "1" ]; then
  SPEED_TXT=$(python3 "$FILTER_SPEED" "$REPO_DIR/result.txt" "$SPEED_LOG" --min "$MIN_SPEED" 2>&1) \
    || { log "txt 速度过滤失败: $SPEED_TXT"; exit 1; }
  log "二次速度过滤(txt): $SPEED_TXT"
fi

cd "$REPO_DIR"
git add result.m3u result-lite.m3u result-vod.m3u result.txt epg.gz tvboxmuti.json live-backup.m3u live-backup-report.json tvbox-sites.json tvbox-sites-pick.json tvbox-sites-report.json tvbox-sites-quality.json tvbox-sites-page-report.json 2>/dev/null || true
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
  # 主动清 jsDelivr 缓存，让主页加速地址(cdn.jsdelivr.net)随本次推送更新。
  # 注意 purge 不覆盖 gcore.jsdelivr.net 独立线路。
  [ -f "$REPO_DIR/purge-cdn.sh" ] && /bin/bash "$REPO_DIR/purge-cdn.sh"
else
  log "推送失败，提交已保留在本地，下轮自动补推"
  exit 1
fi
echo "$SIG" > "$STATE_FILE"
log "=== 同步完成 ==="
