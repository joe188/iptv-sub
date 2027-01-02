#!/usr/bin/env python3
"""影视仓 sites 质量实测：HTTP 采集接口可用性 + JS/PY 脚本语法与可达性。

用法：
    python3 test-tvbox-sites.py                    # 实测 tvbox-sites.json
    python3 test-tvbox-sites.py --input tvbox-sites-pick.json
    python3 test-tvbox-sites.py --workers 24 --timeout 8
    python3 test-tvbox-sites.py --apply             # 剔除实测 FAIL 后覆盖输入并重建精选

输出：
    tvbox-sites-quality.json   逐条结果 + 统计摘要
"""
import argparse
import ast
import collections
import concurrent.futures
import json
import os
import re
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
CTX = ssl._create_unverified_context()
BAD_BODY = re.compile(r"<!doctype html|<html|请购买|授权码|需要登录|请先登录|访问受限|403 forbidden", re.I)
PAY_LOAD = re.compile(r"api\.php|provide/vod|apijson|xml\.php|cjapi|/api/(json|list)", re.I)
# 确定性失败：不值得复测，直接剔除（HTTP 状态码或接口业务码）
DEFINITIVE_RE = re.compile(r"HTTP Error (400|401|403|404|410|423)|api code=(400|401|403|404|410|423)|invalid url|js syntax error|py syntax error", re.I)


def is_definitive(detail):
    return bool(DEFINITIVE_RE.search(str(detail or "")))


def safe_url(u):
    try:
        p = urllib.parse.urlsplit(u.strip())
        if not p.scheme or not p.hostname:
            return None
        host = p.hostname.encode("idna").decode()
        if p.port:
            host += f":{p.port}"
        return urllib.parse.urlunsplit((
            p.scheme, host,
            urllib.parse.quote(p.path or "/", safe="/%:@!$&'()*+,;="),
            urllib.parse.quote(p.query, safe="=&%?+;,:@/!$'()*"),
            p.fragment,
        ))
    except Exception:
        return None


def classify(api):
    a = str(api or "").strip()
    if not a:
        return "EMPTY"
    if a.startswith("csp_"):
        return "SPIDER"
    if a.startswith(("./", "/")):
        return "LOCAL"
    if not a.startswith(("http://", "https://")):
        return "OTHER"
    path = urllib.parse.urlsplit(a).path.lower()
    if path.endswith(".js"):
        return "JS"
    if path.endswith(".py"):
        return "PY"
    if path.endswith(".json") or path.endswith(".txt"):
        return "DATA"
    return "HTTP_API"


def probe_url(url, timeout, expect_data=False):
    u = safe_url(url)
    if not u:
        return "FAIL", "invalid url", 0, 0
    t0 = time.monotonic()
    try:
        req = urllib.request.Request(u, headers=UA)
        with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
            raw = r.read(3 * 1024 * 1024)
            ctype = r.headers.get("Content-Type", "")
            code = r.status
        ms = round((time.monotonic() - t0) * 1000)
        if code != 200:
            return "FAIL", f"HTTP {code}", ms, len(raw)
        if len(raw) < 24:
            return "FAIL", "empty body", ms, len(raw)
        text = raw.decode("utf-8-sig", "replace")
        if ctype.startswith("image/") or raw[:4] in (b"\xff\xd8\xff\xe0", b"\x89PNG"):
            return "FAIL", "image response", ms, len(raw)
        if BAD_BODY.search(text[:800]):
            return "FAIL", "html/login/pay page", ms, len(raw)
        if expect_data:
            st = text.lstrip().lstrip("\ufeff")
            if st.startswith(("{", "[")):
                try:
                    j = json.loads(st)
                    if isinstance(j, dict):
                        if j.get("code") not in (None, 200, 0, "200", "0", 1, "1"):
                            return "FAIL", f"api code={j.get('code')}", ms, len(raw)
                        for k in ("list", "data", "urls", "sites", "vod", "results"):
                            v = j.get(k)
                            if isinstance(v, (list, dict)) and len(v) > 0:
                                return "OK", f"json:{k}={len(v)}", ms, len(raw)
                        return "WARN", "json empty list", ms, len(raw)
                    if isinstance(j, list) and len(j) > 0:
                        return "OK", f"json:list={len(j)}", ms, len(raw)
                    return "WARN", "empty json", ms, len(raw)
                except Exception as e:
                    return "FAIL", f"bad json: {type(e).__name__}", ms, len(raw)
            if "<rss" in st.lower() or "<list" in st.lower() or "<video" in st.lower():
                return "OK", "xml", ms, len(raw)
            return "WARN", "non-json/xml text", ms, len(raw)
        return "OK", "reachable", ms, len(raw)
    except Exception as e:
        return "FAIL", f"{type(e).__name__}: {str(e)[:60]}", round((time.monotonic() - t0) * 1000), 0


def check_script(kind, url, timeout):
    u = safe_url(url)
    if not u:
        return "FAIL", "invalid url", 0, 0
    t0 = time.monotonic()
    try:
        req = urllib.request.Request(u, headers=UA)
        with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
            body = r.read(3 * 1024 * 1024)
            ctype = r.headers.get("Content-Type", "")
            code = r.status
        ms = round((time.monotonic() - t0) * 1000)
        size = len(body)
        if code != 200:
            return "FAIL", f"HTTP {code}", ms, size
        if size < 24:
            return "FAIL", "empty body", ms, size
        text = body.decode("utf-8-sig", "replace")
        if ctype.startswith("image/") or BAD_BODY.search(text[:800]):
            return "FAIL", "html/login/pay page", ms, size
        if "function" not in text and "var " not in text and "class " not in text and "def " not in text:
            return "WARN", "script keywords missing", ms, size
        if kind == "PY":
            ast.parse(text)
            return "OK", "py syntax ok", ms, size
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
            f.write(text)
            path = f.name
        try:
            p = subprocess.run(["node", "--check", path], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, text=True, timeout=12)
            if p.returncode == 0:
                return "OK", "js syntax ok", ms, size
            return "FAIL", "js syntax error", ms, size
        finally:
            os.unlink(path)
    except SyntaxError as e:
        return "FAIL", f"{kind.lower()} syntax error: line {e.lineno}", round((time.monotonic() - t0) * 1000), 0
    except Exception as e:
        return "FAIL", f"{type(e).__name__}: {str(e)[:60]}", round((time.monotonic() - t0) * 1000), 0


def test_site(site, timeout):
    api = str(site.get("api") or "").strip()
    kind = classify(api)
    name = str(site.get("name") or "")
    if kind in ("SPIDER", "LOCAL", "EMPTY", "OTHER"):
        return kind, "SKIP", "needs client/jar", 0, 0
    if kind in ("JS", "PY"):
        st, dt, ms, sz = check_script(kind, api, timeout)
        return kind, st, dt, ms, sz
    # HTTP_API / DATA: 先试原始 URL，再试 MACCMS ?ac=list；任一有效即通过
    candidates = [api]
    if kind == "HTTP_API" and "ac=" not in api.lower() and PAY_LOAD.search(api):
        candidates.append(api + ("&" if "?" in api else "?") + "ac=list")
    best = None
    for u in candidates:
        st, dt, ms, sz = probe_url(u, timeout, expect_data=(kind == "HTTP_API"))
        if st == "OK":
            return kind, st, dt, ms, sz
        if best is None or (st == "WARN" and best[0] == "FAIL"):
            best = (st, dt, ms, sz)
    return kind, *best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.dirname(os.path.abspath(__file__)))
    ap.add_argument("--input", default="tvbox-sites.json")
    ap.add_argument("--output", default="tvbox-sites-quality.json")
    ap.add_argument("--workers", type=int, default=24)
    ap.add_argument("--timeout", type=int, default=8)
    ap.add_argument("--apply", action="store_true", help="剔除 FAIL 站点并重建精选")
    ap.add_argument("--retest-fail", action="store_true", help="只复测上轮 FAIL 条目并合并结果")
    args = ap.parse_args()

    d = args.dir
    inp = args.input if os.path.isabs(args.input) else os.path.join(d, args.input)
    cfg = json.load(open(inp, encoding="utf-8"))
    out_p = args.output if os.path.isabs(args.output) else os.path.join(d, args.output)
    prev = None
    results = []
    prev_nondef_fail = set()
    if args.retest_fail and os.path.exists(out_p):
        prev = json.load(open(out_p, encoding="utf-8"))
        prev_by_key = {r["key"]: r for r in prev["results"]}
        prev_nondef_fail = {r["key"] for r in prev["results"]
                            if r.get("status") == "FAIL" and not r.get("definitive")}
        # 复测非确定性失败 + 上一轮没有记录的新站点；423/404/语法错等确定性失败维持 FAIL
        def _need(s):
            p = prev_by_key.get(s.get("key"))
            if p is None:
                return True
            return p.get("status") == "FAIL" and not p.get("definitive")
        sites = [s for s in cfg["sites"] if _need(s)]
        cfg_keys = {s.get("key") for s in cfg["sites"]}
        results = [r for r in prev["results"]
                   if r["key"] in cfg_keys and (r["status"] != "FAIL" or r.get("definitive"))]
    else:
        sites = cfg["sites"]
    t0 = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(test_site, s, args.timeout): s for s in sites}
        for fut in concurrent.futures.as_completed(futs):
            s = futs[fut]
            try:
                kind, st, dt, ms, sz = fut.result()
            except Exception as e:
                kind, st, dt, ms, sz = "ERR", "FAIL", type(e).__name__, 0, 0
            results.append({
                "key": s.get("key"), "name": s.get("name"), "api": s.get("api"),
                "kind": kind, "status": st, "detail": dt, "ms": ms, "bytes": sz,
                "definitive": bool(st == "FAIL" and is_definitive(dt)),
            })

    by_status = collections.Counter(r["status"] for r in results)
    by_kind = collections.defaultdict(collections.Counter)
    for r in results:
        by_kind[r["kind"]][r["status"]] += 1
    summary = {
        "tested_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "input": os.path.basename(inp),
        "total": len(results),
        "elapsed_sec": round(time.monotonic() - t0, 1),
        "retest_fail": bool(args.retest_fail),
        "rounds": (prev.get("summary", {}).get("rounds", 1) + 1) if prev else 1,
        "status": dict(by_status),
        "by_kind": {k: dict(v) for k, v in by_kind.items()},
        "testable": by_status["OK"] + by_status["WARN"] + by_status["FAIL"],
        "definitive_fail": sum(1 for r in results if r.get("definitive")),
        "pass_rate": round(100.0 * by_status["OK"] / max(1, by_status["OK"] + by_status["WARN"] + by_status["FAIL"]), 1),
    }
    report = {"summary": summary, "results": results}
    with open(out_p, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, separators=(",", ":"))

    print(f"[tvbox-quality] {summary['elapsed_sec']}s · 总 {summary['total']} · "
          f"OK {by_status['OK']} / WARN {by_status['WARN']} / FAIL {by_status['FAIL']} / "
          f"SKIP {by_status['SKIP']} · 可测通过率 {summary['pass_rate']}%")

    if args.apply:
        # 确定性失败立即剔除；瞬态失败（502/超时等）首次保留，下一轮复测仍失败才剔除
        bad = {r["key"] for r in results
               if r["status"] == "FAIL"
               and (r.get("definitive") or (args.retest_fail and r["key"] in prev_nondef_fail))}
        cfg["sites"] = [s for s in cfg["sites"] if s.get("key") not in bad]
        with open(inp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, separators=(",", ":"))
        pick = os.path.join(d, "tvbox-sites-pick.json")
        if os.path.abspath(inp) == os.path.abspath(os.path.join(d, "tvbox-sites.json")) and os.path.exists(pick):
            pc = dict(cfg)
            # 精选优先放实测通过的（OK/WARN），再补 SKIP（需客户端 jar 才能验证的 spider）
            rank = {"OK": 0, "WARN": 1, "SKIP": 2, "FAIL": 3}
            stat = {r["key"]: r.get("status") for r in results}
            order = sorted(range(len(cfg["sites"])),
                           key=lambda i: (rank.get(stat.get(cfg["sites"][i].get("key")), 3), i))
            pick_limit = int(os.environ.get("TVBOX_PICK_LIMIT", "300"))
            pc["sites"] = [cfg["sites"][i] for i in order[:pick_limit]]
            with open(pick, "w", encoding="utf-8") as f:
                json.dump(pc, f, ensure_ascii=False, separators=(",", ":"))
        print(f"[tvbox-quality] 已剔除 FAIL {len(bad)} 条 → 剩余 {len(cfg['sites'])}")


if __name__ == "__main__":
    sys.exit(main())
