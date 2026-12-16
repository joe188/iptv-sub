#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 result.m3u 生成精简版 result-lite.m3u：剔除县级地方台(☘️组)，只留央视/卫视/电影/体育/动画/港澳台等主流频道。
给 FreeBox 等客户端用，频道数 913 -> ~360，加载更快。
用法: gen-lite.py [result.m3u] [result-lite.m3u]
"""
import sys, re

src = sys.argv[1] if len(sys.argv) > 1 else 'result.m3u'
dst = sys.argv[2] if len(sys.argv) > 2 else 'result-lite.m3u'

lines = open(src, encoding='utf-8').read().splitlines()
out = [lines[0]] if lines and lines[0].startswith('#EXTM3U') else ['#EXTM3U']
kept = 0
pending = None
for l in lines[1:]:
    if l.startswith('#EXTINF'):
        pending = l
        continue
    if pending is not None and l.strip() and not l.startswith('#'):
        m = re.search(r'group-title="([^"]*)"', pending)
        g = m.group(1) if m else ''
        # 剔除所有 ☘️ 开头的地方台分组
        if not g.startswith('☘️'):
            out.append(pending)
            out.append(l)
            kept += 1
        pending = None
    elif l.startswith('#') and not l.startswith('#EXTINF'):
        # 保留头部的 x-tvg-url 等元信息行（在首个 EXTINF 之前）
        if kept == 0 and pending is None:
            out.append(l)
open(dst, 'w', encoding='utf-8').write('\n'.join(out) + '\n')
print(f'精简版 {dst}: {kept} 条（剔除了地方台）')
