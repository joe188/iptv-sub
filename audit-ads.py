#!/usr/bin/env python3
# 扫描 m3u 中广告/导流链接，自动扩大黑名单，生成净化版。
# 三层规则：
#   1) 域名黑名单 ad-domains.txt（自动累积，命中即删）
#   2) 泛化导流特征（虎牙/斗鱼直播间 ID、短域名带跳转参数等，命中即删并自动加入黑名单）
#   3) 低置信可疑（咪咕/php/非常规 TLD 等，仅报告不删）
# 用法：
#   python3 audit-ads.py result.m3u                 # 报告
#   python3 audit-ads.py result.m3u --clean          # 生成净化版并更新黑名单
#   python3 audit-ads.py result.m3u --clean --no-learn  # 不自动加入黑名单
import re, sys, os, collections, argparse
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
BLACKLIST = os.path.join(HERE, "ad-domains.txt")

ap = argparse.ArgumentParser()
ap.add_argument("m3u")
ap.add_argument("--clean", action="store_true", help="生成过滤后的 .clean.m3u")
ap.add_argument("--report", default="", help="报告输出路径")
ap.add_argument("--no-learn", action="store_true", help="不把新发现域名写入黑名单")
ap.add_argument("--min-hits", type=int, default=2, help="同一域名导流特征出现>=N次才自动封禁(默认2)")
args = ap.parse_args()

# ---------- 白名单：正规媒体/广电/教育/政府域名，永不删除 ----------
WHITELIST = [
    r"(^|\.)cctv\.com$", r"(^|\.)cntv\.cn$", r"(^|\.)cgtn\.com$",
    r"(^|\.)cctv\.cn$", r"(^|\.)crtv\.cn$", r"(^|\.)cnr\.cn$",
    r"\.gov\.cn$", r"\.edu\.cn$", r"\.ac\.cn$", r"\.org\.cn$",
    r"(^|\.)people\.com\.cn$", r"(^|\.)xinhuanet\.com$",
    r"(^|\.)hrbtv\.net$", r"(^|\.)hljtv\.com$", r"(^|\.)hebyun\.com\.cn$",
    r"(^|\.)nbs\.cn$", r"(^|\.)xntv\.tv$", r"(^|\.)lytv\.com\.cn$",
    r"(^|\.)sxmty\.com$", r"(^|\.)liangtv\.cn$", r"(^|\.)jilintv\.cn$",
    r"(^|\.)kankanlive\.com$", r"(^|\.)quklive\.com$", r"(^|\.)vzan\.com$",
    r"(^|\.)hugd\.com$", r"(^|\.)homecdn\.com$", r"(^|\.)qingting\.fm$",
    r"(^|\.)kwimgs\.com$", r"(^|\.)bdstatic\.com$",
]

# ---------- 泛化导流特征：命中即删并自动学习域名 ----------
GENERIC_AD = [
    (r"/huya/\d+", "虎牙直播间转链"),
    (r"/douyu/\d+|douyu\.com/\d+", "斗鱼直播间转链"),
    (r"/yy/\d+", "YY/虎牙数字房间导流"),
    (r"huyazhibo\.de5\.net/\?id=\d+|/[?&]id=\d{7,}", "虎牙聚合ID导流"),
    (r"tv123\.cc\.cd/live\.php\?[^\s]*sig=", "短链带签名跳转"),
    (r"metshop\.top", "电商域名挂直播"),
    (r"^https?://[^/]*\d{6,}\.(top|xyz|cc|cd|us|ci|vip|club)/", "纯数字短域名导流"),
    (r"\.mp4([?#]|$)", "点播充直播（直播订阅中 mp4 必为点播）"),
    (r"recording_\d{8,}|merged_1[0-9]{12,}", "录播/回放充直播（URL 带录制时间戳）"),
    (r"bdstatic\.com/.*merged_\d+", "百度分享录播流（实测为 2024 春晚回放冒充 CCTV-2）"),
    (r"cztv(cloud)?\.com(:\d+)?/channels/lantian/channel21/", "CCTV-13 名下的浙江 lantian 冻结源（SEQ 不推进、戳 2023，实为旧节目）"),
    (r"36\.110\.54\.118:866/hls/4/", "CCTV-4 名下的冻结流（全服务器仅 hls/4 陈旧114天、SEQ 不推进，其余编号当天实时）"),
    # 2026-12-24 用户实测：CHC家庭影院名下的 hls/16 实际播风云音乐（上游编号漂移），精确剔除
    (r"113\.195\.172\.192:1808/hls/16/index\.m3u8", "CHC家庭影院错配风云音乐（上游编号漂移，仅剔除该编号）"),
    # 2026-12-26 用户实测：198.204.228.26 整域插播医药广告（明慕金丹 400-788-3916，CHC动作电影/CCTV-16 均中招）
    (r"198\.204\.228\.26", "医药广告整域封禁（明慕金丹 400-788-3916）"),
    # 2026-12-17 全量冻结流扫描：858 条 m3u8 两级检测(Last-Modified + SEQ 推进)，
    # 确认 13 条冻结/回放流。均按 host+具体频道号精确匹配，同 host 其他 LIVE 线路保留。
    (r"file\.ysxtv\.cn/.*/channellive/channel4/", "营山/汶川 (channellive channel4，陈旧1700天 SEQ 停滞)"),
    (r"file\.qmxrmt\.com/.*/channellive/channel108622/", "祁门综合 (channel108622，SEQ 停滞)"),
    (r"lxfile\.lxxcb\.cn(:80)?/.*/channellive/channel103799/", "泸县新闻综合 (channel103799，陈旧755天 SEQ 停滞)"),
    (r"m3u8\.channel\.wsrtv\.com\.cn/.*/channellive/channel[78]/", "山西卫视/文山 (channel7/8，陈旧1672天 SEQ 停滞)"),
    (r"m3u8channel\.yunxya\.com/.*/channellive/channel100028/", "东莞新闻综合 (channel100028，陈旧876天 SEQ 停滞)"),
    (r"bp-resource-dfl\.bestv\.cn/155/3/", "东方卫视 (bestv /155/3/ 冻结；/148/3/ 是 LIVE 保留)"),
    (r"txmov2\.a\.kwimgs\.com/.*_hlsb\.m3u8", "湖南卫视 点播回放(kwimgs hlsb, 带ENDLIST/SEQ=0)"),
    # cztv lantian 系列冻结流：PDT(EXT-X-PROGRAM-DATE-TIME) 陈旧 2019~2025 年，
    # 102 条 URL 涉及 40 个 channel。同域名另有 17 个 channel 为当天实时流(SXshangyu等)，
    # 故按 channel 精确剔除，不整域封禁。用 PDT 而非序号判定，避免轮询间隔误判。
    (r"cztv(cloud)?\.com(:\d+)?/.*/lantian/(?:SXdongyang1|SXqingyuan1|SXsuichang1|SXwencheng1|SXxinchang1|SXxinchang2|sxchannel05|sxchannel06|SXcangnan1|SXdongtou1|SXshengsi1|SXyongjia1|channel001|channel002|channel003|channel004|channel005|channel006|channel007|channel008|channel009|channel010|channel012|SXkaihua1|SXkaihua2|SXpinghu2|SXyuhang1|SXyuhang3|channel01|channel03|channel04|channel06|channel07|channel12|SXlanxi1|SXputuo1|SXyuyao1|SXyuyao2|SXyuyao3|SXwuyi1)/",
     "cztv lantian 冻结回放(PDT陈旧2019~2025, 40个channel; 同域名17个channel为当天实时流保留)"),
]
# ---------- 低置信：仅报告 ----------
LOW_CONF = [
    (r"migu\.php", "咪咕跳转页（实测跳官方 m3u8，保留）"),
    (r"\.php([?#]|$)", "php 转链（多数为合法 API 转链，保留）"),
]

def load_blacklist():
    pats = []
    if not os.path.exists(BLACKLIST):
        return pats
    for ln in open(BLACKLIST, encoding="utf-8"):
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        pats.append(s)
    return pats

def host_of(url):
    try:
        h = urlparse(url).hostname or ""
        # IP 地址（纯数字点分）不做去前缀处理
        if re.fullmatch(r"[\d.]+", h):
            return h
        return re.sub(r"^\d+\.", "", h)  # 去掉数字子域前缀
    except Exception:
        return ""

def in_whitelist(host):
    return any(re.search(p, host, re.I) for p in WHITELIST)

def parse(path):
    lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    entries, cur = [], None
    for i, ln in enumerate(lines):
        if ln.startswith("#EXTINF"):
            m = re.search(r",([^,]*)$", ln)
            gt = re.search(r'group-title="([^"]*)"', ln)
            cur = {"line": i+1, "extinf": ln,
                   "name": m.group(1) if m else "",
                   "group": gt.group(1) if gt else "", "url": ""}
        elif ln.startswith("http") and cur is not None:
            cur["url"] = ln
            entries.append(cur)
            cur = None
    return lines, entries

blacklist = load_blacklist()

def classify(e):
    """返回 (level, reasons, host)。level: 'high' 删除 / 'low' 仅报告 / '' 正常"""
    u = e["url"]
    host = host_of(u)
    reasons = []
    blob = e["extinf"] + " " + u
    # 0) 录播/回放充直播：即使域名在白名单也要删（bdstatic 等 CDN 常被用来分享录播）
    for pat, desc in GENERIC_AD:
        if ("录播" in desc or "回放" in desc) and re.search(pat, blob, re.I):
            return "high", [desc], ""
    if not host or in_whitelist(host):
        return "", [], host
    # 1) 黑名单
    for p in blacklist:
        if re.search(p, host, re.I) or re.search(p, u, re.I):
            reasons.append(f"黑名单域名: {p}")
            return "high", reasons, host
    # 2) 泛化导流特征
    for pat, desc in GENERIC_AD:
        if re.search(pat, blob, re.I):
            reasons.append(desc)
            # /huya/ 这类路径特征可能只是该域名的一条导流链接，不代表整个域名都是广告；
            # 只有域名本身可疑（含导流关键词/非常规TLD）才允许自学习封禁域名。
            learnable = bool(re.search(r"(huya|douyu|ottiptv|metshop|shop|live-auth|\.top$|\.xyz$|\.cc\.cd$|\.us\.ci$|\.de5\.net$)", host, re.I))
            return "high", reasons, (host if learnable else "")
    # 3) 低置信
    for pat, desc in LOW_CONF:
        if re.search(pat, blob, re.I):
            reasons.append(desc)
    return ("low" if reasons else ""), reasons, host

lines, entries = parse(args.m3u)
results = [(e, *classify(e)) for e in entries]
high = [(e, r, h) for e, lv, r, h in results if lv == "high"]
low = [(e, r, h) for e, lv, r, h in results if lv == "low"]

out = [f"扫描文件: {args.m3u}",
       f"总条目: {len(entries)}  高置信删除: {len(high)}  待复核(不删): {len(low)}  黑名单域名: {len(blacklist)}", ""]
out.append("=== 高置信删除明细 ===")
for e, r, h in high[:100]:
    out.append(f"L{e['line']:4d} [{e['group']}] {e['name']}")
    out.append(f"       {e['url'][:110]}  → {'; '.join(r)}")
out.append("")
out.append("=== 待复核（不删）按域名 ===")
cnt = collections.Counter(h for e, r, h in low)
for k, v in cnt.most_common(30):
    out.append(f"  {v:4d}  {k}")
report = "\n".join(out)
if args.report:
    open(args.report, "w", encoding="utf-8").write(report + "\n")
    print(f"报告已写入 {args.report}")
else:
    print(report)

# ---------- 自学习：把高置信域名写入黑名单 ----------
learned = []
if args.clean and not args.no_learn:
    host_hits = collections.Counter(h for e, r, h in high if h)
    # 已封禁域名（去转义后）不再重复写入
    existing = set()
    for p in blacklist:
        existing.add(re.sub(r"\\(.)", r"\1", p).lower())
    for host, n in host_hits.items():
        if n >= args.min_hits and host.lower() not in existing:
            learned.append((host, n))
    if learned:
        with open(BLACKLIST, "a", encoding="utf-8") as f:
            f.write("\n# 自动学习新增\n")
            for host, n in learned:
                pat = re.escape(host)
                f.write(pat + "\n")
        print(f"自学习: 新增 {len(learned)} 个域名到黑名单: {', '.join(h for h,n in learned)}")

if args.clean:
    bad_lines = set()
    for e, r, h in high:
        bad_lines.add(e["line"] - 1)
        bad_lines.add(e["line"])
    clean = [ln for i, ln in enumerate(lines) if i not in bad_lines]
    outpath = args.m3u.replace(".m3u", ".clean.m3u")
    open(outpath, "w", encoding="utf-8").write("\n".join(clean) + "\n")
    print(f"净化版: {outpath} (移除 {len(high)} 条 / 总 {len(entries)} 条)")
