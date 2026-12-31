#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从公开直播源抓取备用线路，只保留与 result.m3u 现有频道同名且实测可播的线路。

用法:
    python3 gen-live-backup.py                  # 抓取+实测+生成 live-backup.m3u
    python3 gen-live-backup.py --no-probe       # 跳过实测（调试用）
    python3 gen-live-backup.py --timeout 6 --workers 64 --per-channel 4

输出:
    live-backup.m3u          仅含现有频道的备用线路（同频道名，按分组归类）
    live-backup-report.json  各源实测/命中统计
"""
import argparse
import concurrent.futures as cf
import json
import re
import ssl
import time
import urllib.request
from collections import Counter, defaultdict
from urllib.parse import urlparse

CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE
UA = {"User-Agent": "Mozilla/5.0 (Linux; Android 10) AppleWebKit/537.36"}

SOURCES = [
    ("streamtv_domestic", "https://cdn.jsdelivr.net/gh/QingYan1012/streamtv-sources@main/playlists/domestic.m3u"),
    ("xykt_unf", "https://xykt-fix.github.io/unf.m3u"),
    ("dailyiptv", "https://raw.githubusercontent.com/mymsnn/DailyIPTV/main/outputs/full_validated.m3u"),
    ("iptvorg_cn", "https://iptv-org.github.io/iptv/countries/cn.m3u"),
    ("fanmingming", "https://cdn.jsdelivr.net/gh/fanmingming/live@main/tv/m3u/ipv6.m3u"),
]


def norm(name):
    s = (name or "").split("#")[0]
    s = re.sub(r"[\(（\[【].*?[\)）\]】]", "", s)
    s = s.upper().replace(" ", "").replace("-", "").replace("_", "")
    for w in ("高清", "超清", "蓝光", "标清", "频道", "综合", "HD", "FHD", "1080P", "720P", "50FPS", "25FPS"):
        s = s.replace(w, "")
    s = re.sub(r"4K$", "", s)
    m = re.match(r"^CCTV(\d+)(\+)?", s)
    if m:
        return "CCTV" + m.group(1) + (m.group(2) or "")
    m = re.match(r"^CETV(\d+)", s)
    if m:
        return "CETV" + m.group(1)
    return s


def fetch(url, timeout=40, retries=2):
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:
            last = e
            time.sleep(1 + i)
    raise last


def parse_m3u(text):
    out = []
    cur = None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#EXTINF"):
            m = re.search(r",(.*)$", line)
            cur = (m.group(1).strip() if m else "")
        elif line and not line.startswith("#") and cur is not None:
            out.append((cur, line))
            cur = None
    return out


def probe(item, timeout=6):
    _, u = item
    try:
        req = urllib.request.Request(u, headers=UA)
        with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
            b = r.read(2048)
            return r.status == 200 and (b"#EXTM3U" in b or b"#EXTINF" in b or b".ts" in b)
    except Exception:
        return False


def load_dead_rules(repo):
    pats = []
    try:
        for l in open(f"{repo}/ad-domains.txt", encoding="utf-8"):
            l = l.strip()
            if l and not l.startswith("#"):
                pats.append(re.compile(l, re.I))
    except Exception:
        pass
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("ng", f"{repo}/normalize-groups.py")
        ng = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ng)
        for p in getattr(ng, "DEAD_PATTERNS", []):
            pats.append(re.compile(p, re.I))
    except Exception:
        pass
    return pats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=".")
    ap.add_argument("--timeout", type=int, default=6)
    ap.add_argument("--workers", type=int, default=64)
    ap.add_argument("--per-channel", type=int, default=4)
    ap.add_argument("--no-probe", action="store_true")
    args = ap.parse_args()
    d = args.dir

    m3u = open(f"{d}/result.m3u", encoding="utf-8", errors="replace").read()
    lines = m3u.splitlines()
    epg_line = next((l for l in lines if l.startswith("#EXTM3U")), "#EXTM3U")
    ours = []  # (name, group, url)
    pending = None
    for l in lines[1:]:
        if l.startswith("#EXTINF"):
            pending = l
        elif pending and l.strip() and not l.startswith("#"):
            gm = re.search(r'group-title="([^"]*)"', pending)
            nm = re.search(r",(.*)$", pending)
            ours.append((nm.group(1).strip() if nm else "", gm.group(1) if gm else "", l.strip()))
            pending = None
    our_names = {}
    for n, g, u in ours:
        our_names.setdefault(norm(n), (n, g))
    our_urls = {u for _, _, u in ours}
    dead = load_dead_rules(d)

    report = {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"), "sources": {}, "matched_channels": 0,
              "backup_lines": 0, "per_channel_cap": args.per_channel}
    per_ch = defaultdict(list)
    per_ch_src = defaultdict(Counter)
    seen = set()
    for sname, surl in SOURCES:
        try:
            text = fetch(surl)
            items = parse_m3u(text)
        except Exception as e:
            report["sources"][sname] = {"error": str(e)[:120]}
            continue
        # 只探测与现有频道同名（归一化后）的线路，节省时间
        cand = []
        for n, u in items:
            k = norm(n)
            if k in our_names and u not in our_urls and u not in seen:
                cand.append((k, u))
        if args.no_probe:
            ok = cand
        else:
            with cf.ThreadPoolExecutor(args.workers) as ex:
                flags = list(ex.map(lambda x: probe(x, args.timeout), cand))
            ok = [c for c, f in zip(cand, flags) if f]
        added = 0
        for k, u in ok:
            if any(p.search(u) for p in dead):
                continue
            name, grp = our_names[k]
            if len(per_ch[name]) >= args.per_channel:
                continue
            if per_ch_src[name][sname] >= 2:
                continue
            if u in seen:
                continue
            seen.add(u)
            per_ch_src[name][sname] += 1
            per_ch[name].append((grp, u))
            added += 1
        report["sources"][sname] = {"total": len(items), "candidate": len(cand), "probed_ok": len(ok), "added": added}
        print(f"{sname:20s} 源线路={len(items):5d} 同名候选={len(cand):5d} 实测可播={len(ok):5d} 入库={added:4d}")

    # 输出：按现有 result.m3u 的频道顺序、分组聚类
    out = [epg_line if "x-tvg-url" in epg_line else
           '#EXTM3U x-tvg-url="https://gcore.jsdelivr.net/gh/joe188/iptv-sub@main/epg.gz"']
    order = []
    seen_n = set()
    for n, g, u in ours:
        if n not in seen_n:
            seen_n.add(n)
            order.append((n, g))
    for n, g in order:
        for grp, u in per_ch.get(n, []):
            out.append(f'#EXTINF:-1 tvg-name="{n}" group-title="{g}",{n}')
            out.append(u)
    open(f"{d}/live-backup.m3u", "w", encoding="utf-8").write("\n".join(out) + "\n")

    report["matched_channels"] = len(per_ch)
    report["backup_lines"] = sum(len(v) for v in per_ch.values())
    report["top_channels"] = [{"name": n, "lines": len(v)} for n, v in
                              sorted(per_ch.items(), key=lambda kv: -len(kv[1]))[:20]]
    json.dump(report, open(f"{d}/live-backup-report.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"[live-backup] 匹配频道 {report['matched_channels']} 个 · 备用线路 {report['backup_lines']} 条")


if __name__ == "__main__":
    main()
