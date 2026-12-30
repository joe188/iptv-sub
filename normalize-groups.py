#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""分组归一化：合并装饰前缀分组到标准分组，去重（名称+URL），每频道限5条。
用法: normalize-groups.py <file>   (自动识别 m3u / txt)"""
import re, sys, os

def cctv_order(name):
    """央视组排序：CCTV 按台号在前，CETV 按台号随后，CGTN 等排末尾。"""
    s = name.strip()
    m = re.match(r'^CCTV-?(\d+)(.*)$', s, re.I)
    if m:
        suffix = m.group(2)
        return (0, int(m.group(1)), 1 if suffix.strip() else 0, suffix)
    m = re.match(r'^CETV-?(\d+)(.*)$', s, re.I)
    if m:
        suffix = m.group(2)
        return (1, int(m.group(1)), 1 if suffix.strip() else 0, suffix)
    return (2, 0, 0, name)

RULES = [  # (匹配关键字 -> 标准分组)
    ('央视付费', '💰央视付费频道'),
    ('央视',     '📺央视频道'),
    ('卫视',     '📡卫视频道'),
    ('影视',     '🎬电影频道'),
    ('电影',     '🎬电影频道'),
    ('少儿',     '🪁动画频道'),
    ('动画',     '🪁动画频道'),
    ('咪咕',     '📻咪咕频道'),
    ('NBA',      '🏀NBA频道'),
    ('体育',     '🏀体育频道'),
    ('音乐',     '🎵音乐频道'),
    ('港',       '🌊港·澳·台'),
    ('澳门',     '🌊港·澳·台'),
    ('台湾',     '🌊港·澳·台'),
    ('本地补充', '📺央视频道'),
    ('经典剧场', '🏛经典剧场'),
]
KEEP_EXACT = {'🕘️更新时间'}  # 应用元数据分组保留
NBA_FILE = 'nba.m3u'          # 同目录补充清单，归一化时并入目标 M3U
NBA_GROUP = '🏀NBA频道'
LAST_DEAD = 0

# 按频道名强制归组（优先于 group-title）。CHC = 中影数字电影频道系列，属付费订阅频道，
# 按「付费频道」口径统一归入「💰央视付费频道」（不管上游标成「影视」「电影」还是「央视付费」）。
NAME_RULES = [('CHC', '💰央视付费频道'), ('NBA', NBA_GROUP)]

# 频道名规范化：GUI/demo.txt 标「CHC电影」，但 EPG(epg.gz channel=346) 与实际台标均为
# 「CHC影迷电影」，不改名会导致播放端显示「没有可用的节目信息」。统一改名以命中 EPG。
NAME_ALIAS = {'CHC电影': 'CHC影迷电影'}

def rename_extinf(s, old, new):
    s = s.replace(f'tvg-id="{old}"', f'tvg-id="{new}"')
    s = s.replace(f'tvg-name="{old}"', f'tvg-name="{new}"')
    s = s.replace(f'tvlogo/{old}.png', f'tvlogo/{new}.png')
    return re.sub(r',' + re.escape(old) + r'$', ',' + new, s)

def alias_extinf(s):
    for old, new in NAME_ALIAS.items():
        if old in s:
            s = rename_extinf(s, old, new)
    return s

# 实测频道归属校正：按精确 URL 覆盖频道名（优先级高于上游 tvg-name）。
# 2026-12-26 用户确认：hls/14 实际播 CHC家庭影院，不是 CHC影迷电影。
URL_NAME_OVERRIDE = {
    'http://113.195.172.192:1808/hls/14/index.m3u8': 'CHC家庭影院',
}

# 2026-12-11 全量实测确认不可播，永久剔除（归一化时生效）。
# my9.ltd 302 到 migu 签名链，签名绑定上游出口 IP，客户端拿到 661；
# miguvideo 两站签名过期返 403/605；rtp/gslb 两条返 502/403。
DEAD_PATTERNS = [
    r'my9\.ltd/tv/migu/',
    r'hlsztemgsplive\.miguvideo\.com',
    r'183\.33\.58\.3:8686/rtp/239\.77\.0\.218:5146',
    r'63\.141\.230\.178:82/gslb/zbdq5\.m3u8\?id=cetv1hd',
    # 2026-12-24 用户实测：CHC家庭影院名下的 hls/16 实际播风云音乐（上游编号漂移），
    # 精确剔除该编号，同域其他正常线路保留。
    r'113\.195\.172\.192:1808/hls/16/index\.m3u8',
    # 2026-12-26 用户实测：198.204.228.26 整个域名下 CHC动作电影/CCTV-16 均插播
    # 医药广告（明慕金丹 400-788-3916），整域封禁，防止后续订阅再混入。
    r'198\.204\.228\.26',
    # 2026-12-30 全量 726 条 HLS 两轮实测：45 条失效 + 6 条冻结(PDT 陈旧 8~168h)，
    # 二轮仅保留持续失败项，按 host+频道路径精确剔除（同域其他正常频道保留）。
    r'173\.208\.212\.130:8181/1080p/cctv5\.m3u8',
    r'livehhhttps\.sxrtv\.com/lsdream/q8RVWgs',
    r'38\.75\.136\.137:98/gslb/dsdqbv',
    r'182\.91\.124\.224:8801/tsfile/live/1063_1',
    r'stream\.snrtv\.com/sxbc\-star\-jqHJ45\.m3u8',
    r'livessws\.hnntv\.cn/live/ssws_260111hnntv\.m3u8',
    r'l\.cztvcloud\.com/channels/lantian/(?:SXpinghu1|SXqujiang1)/',
    r'123\.146\.162\.24:8017/c2F0hmi/1000',
    r'phoneal\.qing\.mgtv\.com/nn_live/nn_x64',
    r'phonehw\.qing\.mgtv\.com/nn_live/nn_x64',
    r'tvcdn\.stream3\.hndt\.com/tv/65bd329b017e1000648cd2ed00000000_transios',
    r'stream\.jinjiang\.tv/1/sd',
    r'play\.kankanlive\.com/live/1720583434627241\.m3u8',
    r'play\.kankanlive\.com/live/1656487214793905\.m3u8',
    r'play\.kankanlive\.com/live/1652755738635915\.m3u8',
    r'play\.kankanlive\.com/live/1720408089419110\.m3u8',
    r'play\.kankanlive\.com/live/1683944827526991\.m3u8',
    r'218\.84\.12\.186:8002/hls/main',
    r'218\.84\.127\.245:1026/hls/main1',
    r'play\.kankanlive\.com/live/1711956137852982\.m3u8',
    r'liveout\.xntv\.tv/a65jur/96iln2\.m3u8',
    r'stream\.hrbtv\.net/shpd/sd',
    r'stream\.hrbtv\.net/shpd/playlist\.m3u8',
    r'hrtv\.118138\.xyz/hr/VklVVFY\.m3u8',
    r'hrtv\.118138\.xyz/hr/5LiJ56uL5paw6Ze7\.m3u8',
    r'hrtv\.118138\.xyz/hr/57\-h57\-g5Y\-w\.m3u8',
    r'hrtv\.118138\.xyz/hr/6Z2W5aSp6LWE6K6v\.m3u8',
    r'hrtv\.118138\.xyz/hr/6Z2W5aSp5pig55S7\.m3u8',
    r'hrtv\.118138\.xyz/hr/6Z2W5aSp55S15b2x\.m3u8',
    r'lbyzztfe\.live\.sxmty\.com/live/hls/645ff4c60e0a49f0a203abbd73dd8be9/',
    r'221\.7\.175\.154:8445/tsfile/live/1018_1',
    r'113\.90\.154\.189:9901/tsfile/live/0005_1',
    r'110\.72\.84\.64:808/hls/14',
    r'110\.72\.84\.47:808/hls/14',
    r'124\.228\.160\.3:9901/tsfile/live/0016_1',
    r'cdnbarinas\.tvzamora\.com/tnthd/index\.m3u8',
    # 2026-12-30 同步回退复测：116.147.152.61:9000 全站返回「比热容实验控制台」HTML，
    # 8.134.101.151/anduo 返回空体，hrtv 两条连续三轮超时；按精确路径/端口剔除。
    r'116\.147\.152\.61:9000',
    r'8\.134\.101\.151/anduo',
    r'hrtv\.118138\.xyz/hr/VFZC5peg57q_5paw6Ze7\.m3u8',
    r'hrtv\.118138\.xyz/hr/5piO54\-g5Y\-w\.m3u8',
]
def is_dead(u):
    return any(re.search(p, u, re.I) for p in DEAD_PATTERNS)

# 2026-12-17 接入 CCSH/IPTV 后新增：按 group-title 剔除点播/非直播组。
# CCSH live_lite.m3u 的「电视剧」组是剧名回放（与凤行/狂飙等），「游戏频道」
# 是 B站/斗鱼游戏直播，均非电视频道直播，混入直播列表会造成点充直播。
# 注意「电影」组中的 CHC 系列付费电影频道属合法直播，保留并由 NAME_RULES 归入「💰央视付费频道」。
DEAD_GROUPS = {'电视剧', '游戏频道', '综艺频道'}
def is_dead_group(g):
    return (g or '').strip() in DEAD_GROUPS

# 付费频道组内把 CHC 全系排在一起，顺序固定：CHC影迷电影 → CHC动作电影 → CHC家庭影院
CHC_ORDER = {'CHC影迷电影': 0, 'CHC动作电影': 1, 'CHC家庭影院': 2}
def chc_order(name):
    if (name or '').startswith('CHC'):
        return (0, CHC_ORDER.get(name, 99))
    return (1, 0)

def canon(g, name=''):
    for kw, std in NAME_RULES:
        if kw.lower() in (name or '').lower(): return std
    if not g or g in KEEP_EXACT: return g
    base = re.sub(r'^[^一-龥]*', '', g)          # 去掉 emoji/符号前缀
    if re.match(r'^(CCTV|央视|凤凰|卫视|影视|少儿|动画|咪咕|体育|音乐|港)', base):
        pass
    # 精确命中已是标准名
    for _, std in RULES:
        if g == std: return std
    for kw, std in RULES:
        if kw in g: return std
    return g  # 省分组等保持原样

def dedupe(items, limit=5):
    seen = set(); out = []
    for n, g, u in items:
        if (n, u) in seen: continue
        seen.add((n, u))
        out.append((n, g, u))
    return out

def norm_m3u(path):
    lines = open(path, encoding='utf-8').read().splitlines()
    head = lines[0] if lines and lines[0].startswith('#EXTM3U') else '#EXTM3U'
    entries = []
    pending = None
    for l in lines[1:]:
        if l.startswith('#EXTINF'):
            if pending is not None:            # 前一个条目没有 URL，补空丢弃
                pass
            m = re.search(r'group-title="([^"]*)"', l)
            nm = re.search(r'tvg-name="([^"]*)"', l)
            nm_val = alias_extinf(nm.group(1) if nm else l.rsplit(',',1)[-1].strip())
            pending = (nm_val, m.group(1) if m else '', alias_extinf(l))
        elif pending is not None and l and not l.startswith('#'):
            u = l.strip()
            n, g, raw = pending
            real = URL_NAME_OVERRIDE.get(u)
            if real and real != n:
                raw = rename_extinf(raw, n, real)
                n = real
            entries.append([n, g, u, raw])
            pending = None
    # 同目录 nba.m3u 作为补充条目并入；自身归一化时不重复并入。
    # 追加在主列表之后，重复 (名称,URL) 会被主列表先占位，央视线路仍留在央视频道组。
    nba_path = os.path.join(os.path.dirname(path), NBA_FILE)
    if os.path.basename(path) != NBA_FILE and os.path.exists(nba_path):
        pending = None
        for l in open(nba_path, encoding='utf-8').read().splitlines()[1:]:
            s = l.strip()
            if s.startswith('#EXTINF'):
                pending = s
            elif pending and s and not s.startswith('#'):
                m = re.search(r'tvg-name="([^"]*)"', pending)
                nm = m.group(1) if m else pending.rsplit(',', 1)[-1].strip()
                entries.append([nm, NBA_GROUP, s, pending])
                pending = None
    global LAST_DEAD
    dead = [e for e in entries if is_dead(e[2]) or is_dead_group(e[1])]
    LAST_DEAD = len(dead)
    if dead: entries = [e for e in entries if not (is_dead(e[2]) or is_dead_group(e[1]))]
    for e in entries: e[1] = canon(e[1], e[0])
    order = []
    for e in entries:
        if e[1] not in order: order.append(e[1])
    # 更新时间组置顶，其余按原出现顺序；央视频道组内按台号数字排序
    key = lambda e: (0 if e[1]=='🕘️更新时间' else 1,
                     order.index(e[1]),
                     cctv_order(e[0]) if e[1] == '📺央视频道' else
                     chc_order(e[0]) if e[1] == '💰央视付费频道' else (0, 0, 0, ''))
    entries.sort(key=key)
    seen = set(); counts = {}; out = [head]
    for n, g, u, raw in entries:
        if (n, u) in seen: continue
        if counts.get(g, 0) >= 2000: continue
        counts[g] = counts.get(g, 0) + 1
        seen.add((n, u))
        out.append(re.sub(r'group-title="[^"]*"', f'group-title="{g}"', raw))
        out.append(u)
    open(path, 'w', encoding='utf-8').write("\n".join(out) + "\n")
    return len(out)//2, len(order)

def norm_txt(path):
    cats, rows, cur = [], [], ''
    for l in open(path, encoding='utf-8').read().splitlines():
        if '#genre#' in l:
            c = canon(l.split(',')[0].strip())
            if c not in cats: cats.append(c)
            cur = c; continue
        if ',' in l and cur:
            n, u = l.split(',', 1)
            rows.append((NAME_ALIAS.get(n.strip(), n.strip()), cur, u.strip()))
    rows = dedupe(rows)
    out = []
    for c in cats:
        rs = [r for r in rows if r[1] == c]
        if not rs and c not in ('🕘️更新时间',): continue
        out.append(f"{c},#genre#")
        out += [f"{n},{u}" for n, _, u in rs]
    open(path, 'w', encoding='utf-8').write("\n".join(out) + "\n")
    return len(rows), len([c for c in cats if any(r[1]==c for r in rows)])

if __name__ == '__main__':
    if len(sys.argv) > 2 and sys.argv[2] == '--check':
        p = sys.argv[1]
        hits = [l.strip() for l in open(p, encoding='utf-8') if is_dead(l.strip())]
        print(f"[check] {os.path.basename(p)} 死链 {len(hits)} 条")
        for h in hits: print('  ' + h[:110])
        sys.exit(2 if hits else 0)
    p = sys.argv[1]
    first = open(p, encoding='utf-8').readline()
    if '#EXTM3U' in first:
        n, g = norm_m3u(p)
    else:
        n, g = norm_txt(p)
    print(f"归一化: {n} 条 / {g} 分组 / 剔除死链 {LAST_DEAD} 条")
