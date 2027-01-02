#!/usr/bin/env python3
"""递归抓取 tvboxmuti.json 中所有多仓/单仓配置，提取真实 sites 并整理去重。

用法：
    python3 crawl-tvbox-sites.py                    # 使用默认输入输出
    python3 crawl-tvbox-sites.py --workers 20 --timeout 25
    python3 crawl-tvbox-sites.py --dry-run           # 只统计不写文件

输出：
    tvbox-sites.json         影视仓可直接导入的合并单仓配置（核心为 sites）
    tvbox-sites-report.json  抓取统计、失败清单、去重与过滤明细
"""

import argparse
import collections
import concurrent.futures
import hashlib
import json
import os
import re
import ssl
import sys
import time
import urllib.parse
import urllib.request

UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json,text/plain,*/*",
}
CTX = ssl._create_unverified_context()

# 明显导流/营销站点，不收录
# 明确不可用/非点播类站点，按名称剔除（官方付费平台需 VIP/登录，直播/音频/磁力/工具类在影视仓站点模式不可用）
UNUSABLE_RULES = [
    # 官方平台源（保留同名采集站：爱奇艺资源/优酷资源/芒果资源/iQIYI采集 等）
    (re.compile(r"腾讯", re.I), "official"),
    (re.compile(r"爱奇艺(?!资源|采集)|爱奇异(?!资源|采集)|iQIYI(?!采集)", re.I), "official"),
    (re.compile(r"优酷(?!资源|采集)", re.I), "official"),
    (re.compile(r"芒果(?!资源|采集)", re.I), "official"),
    (re.compile(r"搜狗(?!资源|采集)", re.I), "official"),
    (re.compile(r"(360\s*[\(（]?\s*官)|官源\s*360", re.I), "official"),
    (re.compile(r"网易公版|酷6|咪咕|央视频|B站|哔哩|bilibili", re.I), "official"),
    # 直播 / 体育直播（影视仓的站点模式不能播这类直播流）
    (re.compile(r"直播|看球|球迷|格斗|Jrs|JRKAN|抓饭|310|88看球|926tv", re.I), "live_sport"),
    # 音频 / KTV / 广播 / 听书
    (re.compile(r"听书|有声|音乐|MV|KTV|歌厅|广播|评书|FM|听歌|酷我|酷狗|蜻蜓|相声|戏曲|A8|清风听", re.I), "audio"),
    # 磁力 / 搜索（无法在影视仓直接播放）
    (re.compile(r"磁力|搜索|搜剧|搜片|盘搜|网盘", re.I), "magnet_search"),
    # 工具 / 配置 / 测试
    (re.compile(r"测试|配置|推送|订阅|设置|历史|收藏|节目单|接口|导航|百忙无果", re.I), "tool"),
]


def unusable_reason(name):
    for rx, tag in UNUSABLE_RULES:
        if rx.search(name or ""):
            return tag
    return None


PROMO_RE = re.compile(
    r"公众号|加群|加Q|QQ群|赞助|捐赠|购买|付费|收费|广告|推广|联系作者|"
    r"请打赏|支持作者|请前往|自行购买|授权码|激活码",
    re.I,
)
# 装饰字符，仅用于比较名称，不影响展示名
DECOR_RE = re.compile(r"[\s┃│┆|·•\[\]【】()（）「」『』♥★☆💰🚀🌕📺🎬🔥⚡✅❌]+")

# 需要用户自己配置网盘/云盘资源的站点（含 123 网盘及各类盘搜/盘4K）
CLOUD_DRIVE_RE = re.compile(
    r"网盘|云盘|盘搜|盘库|盘迷|盘友|盘4k|盘/磁|🔹盘|四盘|混合盘|找盘|爱盘|觅盘|趣盘|米盘|"
    r"夸克|阿里云|阿里┃|阿里巴巴盘|迅雷|天翼|115|123盘|123┃|┃123|123\s*•|123🔹|type=123|光鸭|小雅|"
    r"蓝奏|城通|pikpak|onedrive|dropbox|gdrive|alist|webdav|cloud[\s_-]?drive|"
    r"玩偶|玩歌|装歌|米搜|wanpan|netdisk|pan\.szfx\.top|"
    r"csp_pan|csp_alist|csp_mydrive|csp_yunpan|csp_quark|csp_115|"
    r"csp_tianyi|csp_xunlei|csp_dovx|csp_wo4k|csp_wogg|csp_wobg|"
    r"csp_mogg|csp_duopan|csp_aipan|csp_mipan|csp_qupan|csp_hunhepan|"
    r"csp_v2panguard|csp_s_zpsguard|csp_soai|csp_xpanpan|csp_xiongdipan|"
    r"csp_tgyunpan|csp_time123|csp_my123|csp_pgdouban",
    re.I,
)
# 需要登录/账号/本地凭证文件的站点
LOGIN_RE = re.compile(
    r"登录|登陆|账号|帐号|密码|授权|会员|设置token|login|cookie|token\.txt|"
    r"alitoken|tyitoken|dutoken|p123token|loginpath|username|password|passwd",
    re.I,
)
# 本地 127.0.0.1:9978 读写用户凭证/网盘配置
LOCAL_CRED_RE = re.compile(r"127\.0\.0\.1:9978/file/|file://", re.I)


def clean_json(text):
    """去除字符串外的 // 与 /* */ 注释、尾逗号、BOM。"""
    s = text.lstrip("\ufeff").strip()
    out = []
    in_str = False
    esc = False
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if in_str:
            out.append(c)
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            out.append(c)
            i += 1
            continue
        if s.startswith("//", i):
            j = s.find("\n", i)
            i = n if j < 0 else j
            continue
        if s.startswith("/*", i):
            j = s.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        out.append(c)
        i += 1
    return re.sub(r",\s*([}\]])", r"\1", "".join(out))


def safe_url(u):
    """处理中文域名/路径，避免 urllib ascii 编码报错。"""
    try:
        p = urllib.parse.urlsplit(u.strip())
        if not p.scheme or not p.hostname:
            return None
        host = p.hostname.encode("idna").decode()
        if p.port:
            host += f":{p.port}"
        path = urllib.parse.quote(p.path or "/", safe="/%:@!$&'()*+,;=")
        query = urllib.parse.quote(p.query, safe="=&%?+;,:@/!$'()*")
        return urllib.parse.urlunsplit((p.scheme, host, path, query, p.fragment))
    except Exception:
        return None


def parse_json_loose(text):
    """容错解析：尾逗号/注释/字符串内裸控制字符/多个 JSON 对象拼接。"""
    s = clean_json(text)
    try:
        return json.loads(s)
    except Exception:
        pass
    # 字符串内的未转义控制字符（\r \n \t 等）替换为空格，位置关系不变
    s2 = "".join(" " if ch < " " else ch for ch in s)
    try:
        return json.loads(s2)
    except Exception:
        pass
    # 多对象/前后杂文本：从首个 { 开始解第一个完整对象
    i = s2.find("{")
    if i >= 0:
        try:
            obj, _ = json.JSONDecoder().raw_decode(s2, i)
            return obj
        except Exception:
            pass
    raise ValueError("not json")


def fetch_json(url, timeout, retries=2):
    u = safe_url(url)
    if not u:
        return None, None, "invalid url"
    # raw.githubusercontent.com 直连偶发超时，追加公共镜像回退（去重后按序尝试）
    cands = [u]
    if "raw.githubusercontent.com" in u and not u.startswith("https://gh-proxy"):
        for pre in ("https://gh-proxy.org/", "https://gh-proxy.com/"):
            cands.append(pre + u)
    last = ""
    for attempt in range(retries + 1):
        cu = cands[min(attempt, len(cands) - 1)]
        try:
            req = urllib.request.Request(cu, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
                raw = r.read(4 * 1024 * 1024)
            text = None
            for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk", "latin1"):
                try:
                    text = raw.decode(enc)
                    break
                except Exception:
                    continue
            if text is None:
                return None, u, "decode failed"
            obj = parse_json_loose(text)
            if not isinstance(obj, dict):
                return None, u, "not json object"
            return obj, u, None
        except Exception as e:
            last = f"{type(e).__name__}: {str(e)[:80]}"
            if attempt < retries:
                time.sleep(0.5 * (attempt + 1))
    return None, u, last


def collect_children(obj):
    """返回多仓配置中的子地址列表。"""
    items = obj.get("urls") or obj.get("list") or []
    if isinstance(items, dict):
        items = items.get("urls") or []
    out = []
    for c in items if isinstance(items, list) else []:
        if isinstance(c, str):
            u = c.strip()
            name = ""
        elif isinstance(c, dict):
            u = str(c.get("url") or c.get("api") or "").strip()
            name = str(c.get("name") or "")
        else:
            continue
        if u.startswith("http"):
            out.append((name, u))
    return out


def api_norm(s):
    s = str(s or "").strip().replace("\\/", "/").lower()
    s = re.sub(r"\s+", "", s)
    return s.rstrip("/")


def ext_norm(ext):
    if ext is None or ext == "":
        return ""
    if isinstance(ext, (dict, list)):
        try:
            return json.dumps(ext, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        except Exception:
            return str(ext)
    return str(ext).strip()


def name_clean(s):
    return DECOR_RE.sub("", str(s or "")).lower().strip()


def needs_cloud_or_login(site):
    """判断站点是否依赖用户自己的网盘资源或登录凭证。"""
    name = str(site.get("name") or "")
    api = str(site.get("api") or "")
    ext = site.get("ext")
    ext_s = ext if isinstance(ext, str) else json.dumps(ext, ensure_ascii=False)
    # 所有 4K 站点均依赖网盘/云盘资源
    if re.search(r"4k", name, re.I) or re.search(r"4k", api, re.I):
        return "cloud_drive"
    if CLOUD_DRIVE_RE.search(name) or CLOUD_DRIVE_RE.search(api) or CLOUD_DRIVE_RE.search(ext_s):
        return "cloud_drive"
    if LOGIN_RE.search(name) or LOGIN_RE.search(ext_s) or LOCAL_CRED_RE.search(ext_s):
        return "login"
    # ext 中作为键名的凭证字段
    if isinstance(ext, dict):
        for k in ext:
            if LOGIN_RE.search(str(k)):
                return "login"
    return None


def site_score(site):
    """同名同接口多来源时，选信息更完整、可直接搜索的版本。"""
    score = 0
    for k in ("searchable", "quickSearch", "changeable", "filterable"):
        try:
            if int(site.get(k) or 0):
                score += 2
        except Exception:
            pass
    for k in ("type", "api", "ext", "jar", "playerType", "timeout", "headers", "csp"):
        if site.get(k) not in (None, ""):
            score += 1
    score -= len(str(site.get("name") or ""))
    return score


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.dirname(os.path.abspath(__file__)))
    ap.add_argument("--input", default="tvboxmuti.json")
    ap.add_argument("--output", default="tvbox-sites.json")
    ap.add_argument("--report", default="tvbox-sites-report.json")
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--timeout", type=int, default=20)
    ap.add_argument("--max-depth", type=int, default=2)
    ap.add_argument("--pick-min-hits", type=int, default=2,
                    help="精选配置的最低跨源共现次数，默认 2")
    ap.add_argument("--pick-limit", type=int, default=500,
                    help="精选配置最多保留的站点数，默认 500（0 表示不限）")
    ap.add_argument("--pretty", action="store_true", help="输出缩进格式（默认压缩为单行，避免浏览器渲染卡死）")
    ap.add_argument("--merge-prev", action="store_true",
                    help="与上轮输出合并，保留本次源头临时失败而丢失的站点")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    d = args.dir
    inp = args.input if os.path.isabs(args.input) else os.path.join(d, args.input)
    root = json.load(open(inp, encoding="utf-8"))
    roots = root.get("urls", []) if isinstance(root, dict) else root

    seen_urls = set()
    queue = collections.deque()
    for item in roots:
        if not isinstance(item, dict):
            continue
        u = safe_url(item.get("url", ""))
        if u:
            queue.append((str(item.get("name") or u), u, 0))

    fetched = []
    failures = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        while queue:
            batch = []
            while queue and len(batch) < args.workers * 2:
                batch.append(queue.popleft())
            if not batch:
                break
            futs = {ex.submit(fetch_json, u, args.timeout): (name, u, depth)
                    for name, u, depth in batch}
            for fut in concurrent.futures.as_completed(futs):
                name, u, depth = futs[fut]
                if u in seen_urls:
                    continue
                seen_urls.add(u)
                obj, final_u, err = fut.result()
                if err:
                    failures.append({"source": name, "url": u, "depth": depth, "error": err})
                    continue
                fetched.append({"source": name, "url": final_u or u, "depth": depth, "obj": obj})
                if depth < args.max_depth:
                    for cname, cu in collect_children(obj):
                        cu2 = safe_url(cu)
                        if cu2 and cu2 not in seen_urls:
                            queue.append((f"{name} > {cname}".strip(" >"), cu2, depth + 1))

    # 汇总 sites 与基础配置
    site_map = {}
    promo_filtered = 0
    invalid_filtered = 0
    cloud_filtered = 0
    login_filtered = 0
    unusable_filtered = 0
    unusable_by = {}
    raw_sites = 0
    top_meta = {}
    lives = []
    parses = []
    for f in fetched:
        obj = f["obj"]
        src = f["source"]
        for k in ("spider", "wallpaper", "logo", "doh"):
            v = obj.get(k)
            if v and k not in top_meta and isinstance(v, (str, dict, list)):
                top_meta[k] = v
        for lv in (obj.get("lives") or []):
            if isinstance(lv, dict) and lv.get("url"):
                lives.append(lv)
        for ps in (obj.get("parses") or []):
            if isinstance(ps, dict) and (ps.get("key") or ps.get("name")):
                parses.append(ps)
        sites = obj.get("sites") or []
        if not isinstance(sites, list):
            continue
        raw_sites += len(sites)
        for s in sites:
            if not isinstance(s, dict):
                invalid_filtered += 1
                continue
            name = str(s.get("name") or "").strip()
            key = str(s.get("key") or "").strip()
            api = str(s.get("api") or "").strip()
            ext = s.get("ext")
            if not (name or key) or not (api or ext or str(s.get("type") or "") in ("0", "1")):
                invalid_filtered += 1
                continue
            if PROMO_RE.search(name):
                promo_filtered += 1
                continue
            ureason = unusable_reason(name)
            if ureason:
                unusable_filtered += 1
                unusable_by[ureason] = unusable_by.get(ureason, 0) + 1
                continue
            reason = needs_cloud_or_login(s)
            if reason == "cloud_drive":
                cloud_filtered += 1
                continue
            if reason == "login":
                login_filtered += 1
                continue
            dk = (api_norm(api), ext_norm(ext), str(s.get("type") or ""))
            if dk not in site_map:
                site_map[dk] = {"site": dict(s), "sources": [], "hits": 0}
            rec = site_map[dk]
            rec["hits"] += 1
            if src not in rec["sources"]:
                rec["sources"].append(src)
            if site_score(s) > site_score(rec["site"]):
                rec["site"] = dict(s)

    # 保证 key 唯一、排序（出现次数多优先），清理无用字段
    used_keys = set()
    ordered = []
    picked = []
    for rec in sorted(site_map.values(), key=lambda r: (-r["hits"], name_clean(r["site"].get("name")))):
        site = dict(rec["site"])
        key = str(site.get("key") or "").strip() or "site_" + hashlib.md5(
            (api_norm(site.get("api")) + ext_norm(site.get("ext"))).encode()
        ).hexdigest()[:8]
        if key in used_keys:
            h = hashlib.md5((api_norm(site.get("api")) + ext_norm(site.get("ext"))).encode()).hexdigest()[:6]
            key = f"{key}_{h}"
        used_keys.add(key)
        site["key"] = key
        ordered.append(site)
        if rec["hits"] >= args.pick_min_hits and (args.pick_limit <= 0 or len(picked) < args.pick_limit):
            picked.append(site)

    # 去重 lives / parses
    seen_lv = set()
    lives_out = []
    for lv in lives:
        u = api_norm(lv.get("url"))
        if u and u not in seen_lv:
            seen_lv.add(u)
            lives_out.append(lv)
    seen_ps = set()
    parses_out = []
    for ps in parses:
        pk = str(ps.get("key") or ps.get("name") or "").lower()
        if pk and pk not in seen_ps:
            seen_ps.add(pk)
            parses_out.append(ps)

    def build_config(sites):
        cfg = {
            "spider": top_meta.get("spider") or "",
            "wallpaper": top_meta.get("wallpaper") or "",
            "logo": top_meta.get("logo") or "",
            "sites": sites,
        }
        if lives_out:
            cfg["lives"] = lives_out
        if parses_out:
            cfg["parses"] = parses_out
        return cfg

    out_p = args.output if os.path.isabs(args.output) else os.path.join(d, args.output)
    pick_p = os.path.join(os.path.dirname(out_p), "tvbox-sites-pick.json")
    rep_p = args.report if os.path.isabs(args.report) else os.path.join(d, args.report)

    # --merge-prev：保留上轮结果里本次源头临时失败而丢失的站点，避免数量塌陷
    kept_prev = 0
    if args.merge_prev and os.path.exists(out_p):
        try:
            prev_cfg = json.load(open(out_p, encoding="utf-8"))
            have = {s.get("key") for s in ordered}
            for s in prev_cfg.get("sites", []):
                if not isinstance(s, dict) or s.get("key") in have:
                    continue
                # 旧结果同样按最新规则复核：网盘/登录/不可用一律不再补回
                if needs_cloud_or_login(s) or unusable_reason(s.get("name") or "") \
                        or PROMO_RE.search(s.get("name") or ""):
                    continue
                ordered.append(s)
                have.add(s.get("key"))
                kept_prev += 1
            if os.path.exists(pick_p):
                prev_pick = json.load(open(pick_p, encoding="utf-8"))
                pk_have = {s.get("key") for s in picked}
                for s in prev_pick.get("sites", []):
                    if args.pick_limit > 0 and len(picked) >= args.pick_limit:
                        break
                    if not isinstance(s, dict) or s.get("key") in pk_have:
                        continue
                    if needs_cloud_or_login(s) or unusable_reason(s.get("name") or "") \
                            or PROMO_RE.search(s.get("name") or ""):
                        continue
                    if True:
                        picked.append(s)
                        pk_have.add(s.get("key"))
        except Exception:
            pass

    merged = build_config(ordered)
    pick_cfg = build_config(picked)

    report = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "root_entries": len(roots),
        "fetched_configs": len(fetched),
        "failed_urls": len(failures),
        "raw_sites": raw_sites,
        "dedup_sites": len(ordered),
        "pick_sites": len(picked),
        "pick_min_hits": args.pick_min_hits,
        "removed_duplicates": raw_sites - len(ordered) - promo_filtered - invalid_filtered - cloud_filtered - login_filtered,
        "promo_filtered": promo_filtered,
        "invalid_filtered": invalid_filtered,
        "cloud_drive_filtered": cloud_filtered,
        "login_filtered": login_filtered,
        "unusable_filtered": unusable_filtered,
        "unusable_by": unusable_by,
        "lives": len(lives_out),
        "parses": len(parses_out),
        "kept_prev": kept_prev,
        "failures": failures,
        "top_shared": [
            {"name": r["site"].get("name"), "api": r["site"].get("api"),
             "hits": r["hits"], "sources": r["sources"][:6]}
            for r in sorted(site_map.values(), key=lambda r: -r["hits"])[:20]
        ],
    }

    if not args.dry_run:
        kw = {"ensure_ascii": False, "indent": 2} if args.pretty else {
            "ensure_ascii": False, "separators": (",", ":")}
        with open(out_p, "w", encoding="utf-8") as f:
            json.dump(merged, f, **kw)
        with open(pick_p, "w", encoding="utf-8") as f:
            json.dump(pick_cfg, f, **kw)
        with open(rep_p, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)

    print(f"[tvbox-sites] 配置 {len(fetched)} 成功 / {len(failures)} 失败 · "
          f"sites {raw_sites} → {len(ordered)}（去重 {report['removed_duplicates']} · "
          f"导流 {promo_filtered} · 无效 {invalid_filtered} · 网盘 {cloud_filtered} · "
          f"登录 {login_filtered} · 不可用 {unusable_filtered}）· 精选 {len(picked)}/{args.pick_limit or '∞'} · "
          f"lives {len(lives_out)} · parses {len(parses_out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
