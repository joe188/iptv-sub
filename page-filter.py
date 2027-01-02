#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按页面内容实测过滤：逐站点请求真实列表/详情页，判断页面是否真有可播影视内容。

判定（HTTP 接口类站点，macCMS/JSON 形态）：
  - 列表页返回有效 JSON 且 list 非空，条目有片名
  - 至少一条可点开详情：条目自带播放地址，或 ?ac=videolist&ids=<id> 详情返回播放地址
  - 页面内容命中 网盘/云盘/夸克/磁力/登录/充值/VIP 等 → 剔除（网盘/付费/登录页）
  - 仅返回官方平台地址（腾讯/爱奇艺/优酷/芒果/B站/搜狐）→ 剔除（官方平台页）
  - 空响应/HTML 错误页/403/404/超时 → 剔除（空白页）
JS/PY 脚本类站点：抓脚本源码做保守判定，命中网盘/登录/官方平台特征才剔除，其余保留
（无客户端运行时，无法真正渲染 spider 页面）
SPIDER(csp_*) / 本地 jar：无法页面实测，保留。

用法:
    python3 page-filter.py               # 只报告
    python3 page-filter.py --apply       # 剔除 + 重建精选
"""
import argparse
import concurrent.futures as cf
import json
import os
import re
import ssl
import time
import urllib.parse
import urllib.request

CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE
UA = {"User-Agent": "Mozilla/5.0 (Linux; Android 10) okhttp/3.15"}

OFFICIAL_HOST_RE = re.compile(
    r"(^|\.)(v\.qq\.com|qq\.com|iqiyi\.com|iq\.com|youku\.com|mgtv\.com|bilibili\.com|"
    r"sohu\.com|tv\.sohu\.com|miguvideo\.com|le\.com|pptv\.com|cctv\.com|cntv\.cn)$", re.I)
NETDISK_RE = re.compile(r"网盘|云盘|夸克|阿里云盘|百度网盘|迅雷云盘|磁力|magnet:|pikpak|uc\.cn|aliyundrive", re.I)
PAYLOGIN_RE = re.compile(r"请先登录|请登录|登录后(查看|播放)|开通\s*VIP|会员专享|充值中心|购买会员|付费观看|扫码登录", re.I)
# 脚本源码里的强特征（保守：只在同时缺少采集接口特征时判死）
SCRIPT_NETDISK_RE = re.compile(r"夸克网盘|阿里云盘|百度网盘|磁力链接|magnet:|pikpak", re.I)
SCRIPT_CMS_RE = re.compile(r"provide/vod|/api\.php|ac=videolist|maccms|苹果cms", re.I)


def http_get(url, timeout=10, retries=1):
    url = quote_safe(url)
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
                return r.status, r.read(400000)
        except Exception as e:
            last = e
            if i < retries:
                time.sleep(0.8)
    raise last


def quote_safe(url):
    try:
        q = urllib.parse.urlsplit(url)
        return urllib.parse.urlunsplit((q.scheme, q.netloc.encode("idna").decode("ascii"),
                                        urllib.parse.quote(q.path, safe="/%:@"),
                                        urllib.parse.quote(q.query, safe="=&%/:?+,"), q.fragment))
    except Exception:
        return url


def parse_json_maybe(text):
    t = text.lstrip("\ufeff \r\n\t")
    try:
        return json.loads(t)
    except Exception:
        pass
    m = re.search(r"\{.*\}", t, re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            pass
    return None


def hosts_of(urls):
    out = set()
    for u in urls:
        try:
            h = (urllib.parse.urlsplit(u).hostname or "").lower()
            if h:
                out.add(h)
        except Exception:
            pass
    return out


def page_test(site, timeout):
    """返回 (kind, status, detail)；status: OK / EMPTY / JUNK_NETDISK / JUNK_LOGINPAY / OFFICIAL / ERR"""
    api = str(site.get("api") or "").strip()
    u = api
    # 统一带上分页
    sep = "&" if "?" in u else "?"
    if "ac=" not in u:
        u = u + sep + "ac=videolist&pg=1"
    elif "pg=" not in u:
        u = u + "&pg=1"
    try:
        st, raw = http_get(u, timeout=timeout)
    except Exception as e:
        # 有些接口只接受 ac=list
        try:
            base = api.split("?")[0]
            st, raw = http_get(base + "?ac=list&pg=1", timeout=timeout)
        except Exception as e2:
            return "ERR", "ERR", f"{type(e2).__name__}: {str(e2)[:50]}"
    if st != 200:
        return "ERR", "ERR", f"HTTP {st}"
    text = raw.decode("utf-8", "replace")
    if PAYLOGIN_RE.search(text[:20000]):
        return "JUNK_LOGINPAY", "JUNK", "page=login/pay"
    if NETDISK_RE.search(text[:20000]) and "list" not in text[:400]:
        return "JUNK_NETDISK", "JUNK", "page=netdisk"
    obj = parse_json_maybe(text)
    if not isinstance(obj, dict):
        return "HTML", "ERR", "not json (html/error page)"
    items = obj.get("list")
    if not isinstance(items, list) or not items:
        msg = str(obj.get("msg") or obj.get("message") or "")[:40]
        return "EMPTY", "EMPTY", f"list empty {msg}"
    # 条目有效性
    valid = [it for it in items if isinstance(it, dict) and str(it.get("vod_name") or "").strip()]
    if not valid:
        return "EMPTY", "EMPTY", "no vod_name"
    # 播放地址：条目自带 or 详情页
    plays = []
    for it in valid[:5]:
        pu = str(it.get("vod_play_url") or "")
        if pu:
            plays += re.findall(r"https?://[^\s#$]+", pu)
    if not plays:
        vid = valid[0].get("vod_id") or valid[0].get("id")
        if vid is not None:
            base = api.split("?")[0]
            try:
                st2, raw2 = http_get(f"{base}?ac=videolist&ids={vid}", timeout=timeout)
                o2 = parse_json_maybe(raw2.decode("utf-8", "replace"))
                if isinstance(o2, dict):
                    for it in (o2.get("list") or [])[:1]:
                        plays += re.findall(r"https?://[^\s#$]+", str(it.get("vod_play_url") or ""))
            except Exception:
                pass
    if not plays:
        return "NO_PLAY", "EMPTY", "detail no play url"
    hs = hosts_of(plays)
    if hs and all(OFFICIAL_HOST_RE.search(h) for h in hs):
        return "OFFICIAL", "JUNK", f"play hosts official: {','.join(sorted(hs))[:60]}"
    # 只留能播放的：实测播放地址是否真能出流
    ok, pu, why = play_probe(plays, timeout=min(timeout, 8))
    if not ok:
        return "NO_STREAM", "UNPLAYABLE", f"play probe failed: {why}"
    return "OK", "OK", f"items={len(valid)} plays={len(plays)} play={why}"


def _is_media(b, ctype):
    head = b[:32]
    return (b"#EXTM3U" in b or b"#EXTINF" in b or head[:1] == b"\x47" or b"ftyp" in head
            or "mpegurl" in ctype or "video/" in ctype or "octet-stream" in ctype)


def _extract_m3u8(text):
    t = text.replace("\\/", "/")
    urls = re.findall(r"https?://[^\s'\"<>]+?\.m3u8[^\s'\"<>]*", t)
    return urls[:3]


def play_probe(urls, timeout=8):
    """实测播放地址：直链看是否返回 m3u8/TS/MP4；H5 播放页则从页面提取 m3u8 再测。"""
    last = "no url"
    cand = list(dict.fromkeys(urls))[:4]
    for u in cand:
        try:
            req = urllib.request.Request(quote_safe(u), headers={
                "User-Agent": UA["User-Agent"], "Range": "bytes=0-32768"})
            with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
                code = r.status
                b = r.read(32768)
                ctype = (r.headers.get("Content-Type") or "").lower()
            if code not in (200, 206) or not b:
                last = f"HTTP {code} empty"
                continue
            if _is_media(b, ctype):
                return True, u, f"ctype={ctype[:24]} bytes={len(b)}"
            # 可能是 H5 播放页：提取内嵌 m3u8 再测
            if b"<html" in b[:2048].lower() or b"<script" in b.lower() or "text/html" in ctype:
                for m in _extract_m3u8(b.decode("utf-8", "replace")):
                    try:
                        req2 = urllib.request.Request(quote_safe(m), headers={
                            "User-Agent": UA["User-Agent"], "Range": "bytes=0-16384"})
                        with urllib.request.urlopen(req2, timeout=timeout, context=CTX) as r2:
                            b2 = r2.read(16384)
                            ct2 = (r2.headers.get("Content-Type") or "").lower()
                        if r2.status in (200, 206) and _is_media(b2, ct2):
                            return True, m, f"h5->m3u8 ctype={ct2[:24]} bytes={len(b2)}"
                    except Exception as e:
                        last = f"h5 m3u8 {type(e).__name__}: {str(e)[:30]}"
                last = last if "h5" in last else "play page no m3u8"
            else:
                last = f"not media ctype={ctype[:24]}"
        except Exception as e:
            last = f"{type(e).__name__}: {str(e)[:40]}"
            continue
    return False, "", last


def script_test(site, timeout):
    """JS/PY 脚本页面保守判定：只剔除强信号（网盘/付费登录页/仅官方平台域名）。"""
    api = str(site.get("api") or "").strip()
    if not api.startswith(("http://", "https://")):
        return "LOCAL", "SKIP", "local script"
    try:
        st, raw = http_get(api, timeout=timeout)
    except Exception as e:
        return "ERR", "ERR", f"{type(e).__name__}: {str(e)[:50]}"
    if st != 200 or not raw:
        return "ERR", "ERR", f"HTTP {st}"
    s = raw.decode("utf-8", "replace")
    if len(s) < 80:
        return "ERR", "ERR", "script too short"
    if PAYLOGIN_RE.search(s):
        return "JUNK_LOGINPAY", "JUNK", "script=login/pay"
    if SCRIPT_NETDISK_RE.search(s):
        return "JUNK_NETDISK", "JUNK", "script=netdisk"
    hosts = set(hosts_of(re.findall(r"https?://[^\s'\"<>)]+", s)))
    if hosts and all(OFFICIAL_HOST_RE.search(h) for h in hosts) and not SCRIPT_CMS_RE.search(s):
        return "OFFICIAL", "JUNK", f"script hosts official-only: {','.join(sorted(hosts))[:50]}"
    return "OK", "OK", "script ok"


def classify(api):
    a = str(api or "").strip()
    if not a:
        return "EMPTY"
    if a.startswith("csp_"):
        return "SPIDER"
    if a.startswith(("./", "/")):
        return "LOCAL"
    if a.startswith(("http://", "https://")):
        p = urllib.parse.urlsplit(a).path.lower()
        if p.endswith(".js"):
            return "JS"
        if p.endswith(".py"):
            return "PY"
        if p.endswith((".json", ".txt")):
            return "OTHER"
        return "HTTP_API"
    return "OTHER"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=".")
    ap.add_argument("--input", default="tvbox-sites.json")
    ap.add_argument("--report", default="tvbox-sites-page-report.json")
    ap.add_argument("--workers", type=int, default=32)
    ap.add_argument("--timeout", type=int, default=10)
    ap.add_argument("--pick-limit", type=int, default=300)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--only-playable", action="store_true",
                    help="只保留页面实测且有播放地址出流验证通过的 HTTP 接口站点；JS/PY/csp/jar 等无法验证的一并移出")
    args = ap.parse_args()
    d = args.dir
    inp = os.path.join(d, args.input)
    cfg = json.load(open(inp, encoding="utf-8"))
    sites = cfg["sites"]
    todo = []
    for s in sites:
        k = classify(s.get("api"))
        if k == "HTTP_API":
            todo.append((s, "page"))
        elif k in ("JS", "PY"):
            todo.append((s, "script"))
    t0 = time.time()
    results = []
    with cf.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {}
        for s, mode in todo:
            fn = page_test if mode == "page" else script_test
            futs[ex.submit(fn, s, args.timeout)] = (s, mode)
        for fut in cf.as_completed(futs):
            s, mode = futs[fut]
            try:
                kind, status, detail = fut.result()
            except Exception as e:
                kind, status, detail = "ERR", "ERR", f"{type(e).__name__}"
            results.append({"key": s.get("key"), "name": s.get("name"), "api": s.get("api"),
                            "mode": mode, "verdict": kind, "status": status, "detail": detail})
    from collections import Counter
    by_mode = {}
    for r in results:
        by_mode.setdefault(r["mode"], Counter())[r["status"]] += 1
    # 只删有确凿页面证据的：空页/网盘/登录付费/官方/HTML 错页；
    # 网络类 ERR 属瞬态，首次保留，连续两轮 ERR 才剔除
    prev_err = set()
    rep_path = os.path.join(d, args.report)
    if os.path.exists(rep_path):
        try:
            prev_err = {r["key"] for r in json.load(open(rep_path, encoding="utf-8")).get("results", [])
                        if r.get("status") == "ERR"}
        except Exception:
            pass
    bad = [r for r in results
           if r["status"] in ("EMPTY", "JUNK") or (r["status"] == "ERR" and r["key"] in prev_err)]
    report = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "probed": len(results), "elapsed_sec": round(time.time() - t0, 1),
        "by_mode": {k: dict(v) for k, v in by_mode.items()},
        "removed": len(bad) if args.apply else 0,
        "removed_examples": [{"name": r["name"], "verdict": r["verdict"], "detail": r["detail"]} for r in bad[:30]],
        "results": results,
    }
    print(f"[page-filter] {report['elapsed_sec']}s 实测 {len(results)} · " +
          " · ".join(f"{m}:{dict(c)}" for m, c in by_mode.items()))
    if args.apply:
        bad_keys = {r["key"] for r in bad}
        if args.only_playable:
            play_ok = {r["key"] for r in results if r["status"] == "OK" and r["mode"] == "page"}
            # 未做页面实测或无法验证的类型（JS/PY/csp/jar/本地）一律不在"能播放"白名单
            for s0 in sites:
                k0 = classify(s0.get("api"))
                if k0 != "HTTP_API" or s0.get("key") not in play_ok:
                    bad_keys.add(s0.get("key"))
        kept = [s for s in sites if s.get("key") not in bad_keys]
        cfg["sites"] = kept
        json.dump(cfg, open(inp, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
        # 同步更新质量报告与精选（精选优先实测 OK）
        qp = os.path.join(d, "tvbox-sites-quality.json")
        if os.path.exists(qp):
            q = json.load(open(qp, encoding="utf-8"))
            keys = {s.get("key") for s in kept}
            q["results"] = [r for r in q["results"] if r.get("key") in keys]
            st = Counter(r.get("status") for r in q["results"])
            q["summary"]["total"] = len(q["results"])
            q["summary"]["status"] = dict(st)
            bm = {}
            for r in q["results"]:
                bm.setdefault(r.get("kind") or "?", Counter())[r.get("status")] += 1
            q["summary"]["by_kind"] = {k: dict(v) for k, v in bm.items()}
            json.dump(q, open(qp, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
            stat = {r["key"]: r.get("status") for r in q["results"]}
            page_bad = {r["key"] for r in results if r["status"] == "OK"}
            rank = {"OK": 0, "WARN": 1, "SKIP": 2, "FAIL": 3}
            order = sorted(range(len(kept)), key=lambda i: (
                rank.get(stat.get(kept[i].get("key")), 3),
                0 if kept[i].get("key") in page_bad else 1, i))
            pick = dict(cfg)
            pick["sites"] = [kept[i] for i in order[:args.pick_limit]]
            json.dump(pick, open(os.path.join(d, "tvbox-sites-pick.json"), "w", encoding="utf-8"),
                      ensure_ascii=False, separators=(",", ":"))
        json.dump(report, open(os.path.join(d, args.report), "w", encoding="utf-8"),
                  ensure_ascii=False, separators=(",", ":"))
        print(f"[page-filter] 剔除 {len(bad)} 条 → 剩余 {len(kept)}；精选重建 {len(pick['sites'])} 条")
    else:
        json.dump(report, open(os.path.join(d, args.report), "w", encoding="utf-8"),
                  ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":
    main()
