#!/usr/bin/env python3
# 扫描 m3u 中疑似广告/导流/失效链接，输出报告，并可生成净化版。
# 用法：
#   python3 audit-ads.py path/to/result.m3u
#   python3 audit-ads.py path/to/result.m3u --clean   # 生成 result.clean.m3u
import re, sys, collections, argparse

ap = argparse.ArgumentParser()
ap.add_argument("m3u")
ap.add_argument("--clean", action="store_true", help="生成过滤后的 .clean.m3u")
ap.add_argument("--report", default="", help="报告输出路径，默认 stdout")
args = ap.parse_args()

# 规则 1：已知导流/广告/非正规直播域名或路径特征
SUSPICIOUS_DOMAIN = [
    r"metshop\.top",          # 电商域名挂直播转链
    r"tv123\.cc\.cd",         # 短域名聚合
    r"lbds\.us\.ci",          # 非常规国家域名
    r"footyun\.top",
    r"huyazhibo\.de5\.net",
    r"bhzz\.today",
    r"migu\.php",             # 咪咕跳转页
    r"/huya/",                # 虎牙转链（常见于广告导流）
    r"douyu\.com",
    r"bilibili\.com",
    r"\.tk/", r"\.ml/", r"\.ga/", r"\.cf/",
]
# 规则 2：频道名/备注中的推广关键词（含在 EXTINF 行）
AD_NAME_WORDS = [
    "广告", "推广", "赞助", "二维码", "扫码", "加群", "微信", "QQ群",
    "客服", "关注", "代[理发]", "博彩", "彩票", "棋牌", "成人", "福利",
    "免费看", "永久", "http", r"www\.", r"\.com", r"\.top", r"\.xyz",
]
# 规则 3：非直播流后缀（需人工复核，不一定都是广告）
NON_STREAM_EXT = re.compile(r"\.(php|html?|asp|jsp)([?#]|$)", re.I)
# 高置信删除规则：只删这两类（实测为虎牙/电商导流转链），其余仅报告不删
HIGH_CONF = [r"/huya/", r"metshop\.top"]

def is_high_conf(e):
    blob = e["extinf"] + " " + e["url"]
    return any(re.search(p, blob, re.I) for p in HIGH_CONF)

def parse(path):
    lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    entries = []
    cur = None
    for i, ln in enumerate(lines):
        if ln.startswith("#EXTINF"):
            m = re.search(r',([^,]*)$', ln)
            name = m.group(1) if m else ""
            gt = re.search(r'group-title="([^"]*)"', ln)
            group = gt.group(1) if gt else ""
            cur = {"line": i+1, "extinf": ln, "name": name, "group": group, "url": ""}
        elif ln.startswith("http") and cur is not None:
            cur["url"] = ln
            entries.append(cur)
            cur = None
        elif ln.startswith("#EXTM3U"):
            continue
    return lines, entries

def reasons(e):
    r = []
    u = e["url"]
    blob = e["extinf"] + " " + u
    for pat in SUSPICIOUS_DOMAIN:
        if re.search(pat, blob, re.I):
            r.append(f"可疑域名/路径: {pat}")
    for w in AD_NAME_WORDS:
        if re.search(w, e["name"], re.I):
            r.append(f"频道名推广词: {w}")
    if NON_STREAM_EXT.search(u):
        r.append("非直播流后缀(php/html)")
    if e["group"] == "爬取源" and any(p in u for p in ("/huya/", "metshop")):
        r.append("爬取源导流转链")
    return r

lines, entries = parse(args.m3u)
flagged = []
for e in entries:
    rr = reasons(e)
    if rr:
        flagged.append((e, rr))

out = []
out.append(f"扫描文件: {args.m3u}")
high_count = sum(1 for e, rr in flagged if is_high_conf(e))
out.append(f"总条目: {len(entries)}  可疑: {len(flagged)}  高置信删除: {high_count}  待复核: {len(flagged)-high_count}")
out.append("")
out.append("=== 按规则归类 ===")
cnt = collections.Counter()
for e, rr in flagged:
    for x in rr:
        cnt[x] += 1
for k, v in cnt.most_common():
    out.append(f"  {v:4d}  {k}")
out.append("")
out.append("=== 可疑条目明细（前 80）===")
for e, rr in flagged[:80]:
    out.append(f"L{e['line']:4d} [{e['group']}] {e['name']}")
    out.append(f"       {e['url'][:110]}")
    out.append(f"       → {'; '.join(rr)}")

report = "\n".join(out)
if args.report:
    open(args.report, "w", encoding="utf-8").write(report + "\n")
    print(f"报告已写入 {args.report}")
else:
    print(report)

if args.clean:
    high = [(e, rr) for e, rr in flagged if is_high_conf(e)]
    bad_lines = set()
    for e, rr in high:
        bad_lines.add(e["line"] - 1)  # EXTINF 行
        bad_lines.add(e["line"])      # URL 行
    clean = [ln for i, ln in enumerate(lines) if i not in bad_lines]
    outpath = args.m3u.replace(".m3u", ".clean.m3u")
    open(outpath, "w", encoding="utf-8").write("\n".join(clean) + "\n")
    print(f"净化版: {outpath} (高置信移除 {len(high)} 条 / 总可疑 {len(flagged)} 条)")
