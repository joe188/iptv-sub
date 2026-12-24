#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自动同步 LX Music 音源清单：从上游仓库 API 拉目录，与本地 music.json 对比，
有新增/删除才重写文件。同名音源不改动（显示名、地址模板保持稳定）。
用法: python3 refresh-music.py [music.json]   输出: 变更为 0 或 N；失败非 0 退出。"""
import json, sys, os, urllib.request
from concurrent.futures import ThreadPoolExecutor

API = 'https://api.github.com/repos/pdone/lx-music-source/contents/'
RAW = 'https://raw.githubusercontent.com/pdone/lx-music-source/main/'
MIRROR = 'https://gh-proxy.com/https://raw.githubusercontent.com/pdone/lx-music-source/main/'
EXCLUDE = {'.github', 'archive', 'tests', 'docs', 'images', 'tools'}
UA = {'User-Agent': 'Mozilla/5.0 IPTV-SYNC/2.0', 'Accept': 'application/vnd.github+json'}

def has_latest(name):
    """目录存在不等于有 latest.js（如 site/ 只有 data.js/src），须探测避免收录 404 源。"""
    req = urllib.request.Request(RAW + name + '/latest.js', headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status == 200 and len(r.read(64)) > 0
    except Exception:
        return False

def fetch_dirs():
    req = urllib.request.Request(API, headers=UA)
    data = json.load(urllib.request.urlopen(req, timeout=30))
    dirs = sorted(x['name'] for x in data
                  if x.get('type') == 'dir' and x['name'] not in EXCLUDE)
    with ThreadPoolExecutor(max_workers=8) as ex:
        valid = list(ex.map(has_latest, dirs))
    dropped = [d for d, ok in zip(dirs, valid) if not ok]
    if dropped:
        print(f'[music] 跳过无 latest.js 的目录: {dropped}', file=sys.stderr)
    return [d for d, ok in zip(dirs, valid) if ok]

def key_of(src):
    u = src.get('raw', '')
    return u.split('/main/')[1].split('/')[0] if '/main/' in u else ''

def main():
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), 'music.json')
    try:
        dirs = fetch_dirs()
    except Exception as e:
        print(f'[music] 上游读取失败: {e}', file=sys.stderr)
        sys.exit(1)
    if len(dirs) < 5:
        print(f'[music] 上游目录异常({len(dirs)})，放弃', file=sys.stderr)
        sys.exit(1)

    old = json.load(open(path, encoding='utf-8')) if os.path.exists(path) else {}
    old_map = {key_of(s): s for s in old.get('sources', []) if key_of(s)}
    added = [d for d in dirs if d not in old_map]
    removed = [k for k in old_map if k not in dirs]

    # 顺序按上游目录名；已有条目保留其显示名与地址，新增用目录名作显示名
    sources = []
    for d in dirs:
        if d in old_map:
            sources.append(old_map[d])
        else:
            sources.append({'name': d,
                            'raw': RAW + d + '/latest.js',
                            'mirror': MIRROR + d + '/latest.js'})
    changed = len(added) + len(removed)
    if changed:
        from datetime import datetime
        out = {
            'source': 'pdone/lx-music-source',
            'updated': datetime.now().strftime('%Y-%m-%d'),
            'count': len(sources),
            'sources': sources,
        }
        tmp = path + '.tmp'
        open(tmp, 'w', encoding='utf-8').write(json.dumps(out, ensure_ascii=False, indent=2) + '\n')
        os.replace(tmp, path)
    print(f'[music] 上游 {len(dirs)} 音源；新增 {len(added)} {added}；删除 {len(removed)} {removed}；变更 {changed}')
    sys.exit(0)

if __name__ == '__main__':
    main()
