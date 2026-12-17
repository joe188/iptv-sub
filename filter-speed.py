#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地二次速度过滤：读 GUI 测速日志，剔除慢速线路（GUI 重启不会覆盖本规则）。

用法: filter-speed.py <file> [speed.jsonl] [--min 1.0] [--check]
      --check 只读报告，不写文件；无异常 exit 0。

规则：
  1. URL 有测速记录且 speed < min  → 剔除
  2. URL 无测速记录（本地补充/未测速）→ 保留，不动
  3. 同一频道所有已知线路均 < min → 保留最快的 2 条（2026-12-17 从 1 改为 2，抗故障），
     避免整频道消失且不留冗余
默认 speed.jsonl = GUI output/log/result.jsonl

2026-12-17：默认 min 从 1.0 降到 0.6。实测测速分布 p5=0.68/p10=0.81，
1.0 剔除 167 条（含大量 0.6~1.0 可用线），0.6 仅剔 13 条真慢线。
"""
import sys, os, json, re, collections

DEFAULT_SPEED = os.path.expanduser(
    "~/Library/Application Support/IPTV-API/IPTV-API Desktop/output/log/result.jsonl")


def load_speed(path):
    sp = {}
    if not os.path.exists(path):
        return sp
    for line in open(path, encoding="utf-8", errors="replace"):
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("event") != "speed_test.valid_result":
            continue
        u = (d.get("url") or "").strip()
        s = d.get("speed_mib_s")
        if u and isinstance(s, (int, float)):
            sp[u] = float(s)   # 后写覆盖先写（jsonl 追加序=时间序）
    return sp


def chan_of(extinf):
    m = re.search(r'tvg-name="([^"]*)"', extinf)
    if m:
        return m.group(1)
    return extinf.rsplit(",", 1)[-1].strip()


def decide(pairs, sp, min_speed):
    """pairs: [(name, url, ...)] 返回要剔除的索引集合。"""
    byname = collections.defaultdict(list)
    for i, (name, url) in enumerate(pairs):
        byname[name].append(i)
    drop = set()
    for name, idxs in byname.items():
        known = [(i, sp[pairs[i][1]]) for i in idxs if pairs[i][1] in sp]
        slow = [(i, s) for i, s in known if s < min_speed]
        if not slow:
            continue
        # 保底：全部已知线路都慢 → 保留最快的 2 条（抗故障冗余，原为 1 条）
        if len(known) == len(slow):
            keep_ids = {i for i, _ in sorted(slow, key=lambda x: x[1], reverse=True)[:2]}
            drop.update(i for i, _ in slow if i not in keep_ids)
        else:
            drop.update(i for i, _ in slow)
    return drop


def filter_m3u(path, sp, min_speed, check):
    lines = open(path, encoding="utf-8").read().splitlines()
    pairs, meta = [], {}          # idx -> (name,url); 其他行原样
    pending = None
    out_idx = []
    for i, l in enumerate(lines):
        if l.startswith("#EXTINF"):
            pending = chan_of(l)
        elif pending is not None and l.strip() and not l.startswith("#"):
            pairs.append((pending, l.strip()))
            meta[len(pairs) - 1] = (pending, l.strip())
            pending = None
    drop = decide(pairs, sp, min_speed)
    if check:
        return drop, len(pairs)
    # 重建：EXTINF 与其 URL 成对，剔除时整对删
    res = []
    pending_line = None
    pi = 0
    for l in lines:
        if l.startswith("#EXTINF"):
            pending_line = l
            continue
        if pending_line is not None and l.strip() and not l.startswith("#"):
            if pi not in drop:
                res.append(pending_line)
                res.append(l)
            pi += 1
            pending_line = None
        else:
            res.append(l)
    open(path, "w", encoding="utf-8").write("\n".join(res) + "\n")
    return drop, len(pairs)


def filter_txt(path, sp, min_speed, check):
    lines = open(path, encoding="utf-8").read().splitlines()
    pairs, keep = [], []          # (name,url) 与对应原行
    for l in lines:
        if "#genre#" in l or not l.strip():
            keep.append((None, l))
            continue
        if "," in l:
            n, u = l.split(",", 1)
            pairs.append((n.strip(), u.strip()))
            keep.append((len(pairs) - 1, l))
        else:
            keep.append((None, l))
    drop = decide(pairs, sp, min_speed)
    if check:
        return drop, len(pairs)
    out = []
    for tag, l in keep:
        if tag is not None and tag in drop:
            continue
        out.append(l)
    open(path, "w", encoding="utf-8").write("\n".join(out) + "\n")
    return drop, len(pairs)


def main():
    args = sys.argv[1:]
    check = "--check" in args
    args = [a for a in args if a != "--check"]
    min_speed = 0.6  # 2026-12-17 从 1.0 放宽到 0.6
    if "--min" in args:
        k = args.index("--min")
        min_speed = float(args[k + 1])
        del args[k:k + 2]
    if not args:
        print("用法: filter-speed.py <file> [speed.jsonl] [--min 1.0] [--check]", file=sys.stderr)
        sys.exit(2)
    path = args[0]
    speed_path = args[1] if len(args) > 1 else DEFAULT_SPEED
    sp = load_speed(speed_path)
    first = open(path, encoding="utf-8").readline()
    fn = filter_m3u if "#EXTM3U" in first else filter_txt
    drop, total = fn(path, sp, min_speed, check)
    tagged = sum(1 for u in sp if u)  # 仅日志规模，不参与统计输出
    print(f"速度过滤 min={min_speed}: {total} 条 → 剔除 {len(drop)} 条"
          f"（测速日志 {len(sp)} URL{'，只读' if check else ''}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
