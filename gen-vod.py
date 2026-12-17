#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 GUI 原始 m3u 提取点播/剧场/动画/游戏组，生成独立的 result-vod.m3u。
不混入直播列表（live），但保留这些条目供想看点播的用户单独订阅。

用法: gen-vod.py <src.m3u> <out.m3u> [--check]
输入应为归一化前的 raw m3u（点播组尚未被 normalize-groups 剔除）。
"""
import re, sys

VOD_KEYWORDS = ['剧场', '动画', '游戏', '电视剧', '综艺']
VOD_EXACT = {'🪁动画频道', '🎮游戏频道', '🏛经典剧场', '电视剧', '游戏频道', '综艺频道'}


def is_vod(group):
    g = (group or '').strip()
    if g in VOD_EXACT:
        return True
    return any(k in g for k in VOD_KEYWORDS)


def gen(src, out, check=False):
    lines = open(src, encoding='utf-8', errors='replace').read().splitlines()
    head = '#EXTM3U'
    for l in lines[:3]:
        if l.startswith('#EXTM3U'):
            head = l
            break
    res = [head]
    pending = None
    n = 0
    for l in lines[1:]:
        if l.startswith('#EXTINF'):
            m = re.search(r'group-title="([^"]*)"', l)
            pending = (l, m.group(1) if m else '')
        elif pending is not None and l.strip() and not l.startswith('#'):
            if is_vod(pending[1]):
                res.append(pending[0])
                res.append(l.strip())
                n += 1
            pending = None
    if not check:
        open(out, 'w', encoding='utf-8').write("\n".join(res) + "\n")
    return n, len(set(res[1::2]))


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if a != '--check']
    check = '--check' in sys.argv
    if len(args) < 2:
        print('用法: gen-vod.py <src.m3u> <out.m3u> [--check]', file=sys.stderr)
        sys.exit(2)
    n, uniq = gen(args[0], args[1], check)
    print(f'点播清单: {n} 条（去重 {uniq} 条）{"（只读）" if check else ""} -> {args[1]}')
