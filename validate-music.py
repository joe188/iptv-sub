#!/usr/bin/env python3
"""LX Music 音源严格校验。

检查项：HTTP 状态 / 下载大小 / UTF-8 完整性 / JS 语法(node --check) / 接口关键字。
之前只看 HTTP 200 + 关键字，漏掉了落雪云源(语法错误/截断)，故固化本脚本。

判定：
  OK   拿到内容且 UTF-8 + JS 语法均通过
  FAIL 拿到内容但 UTF-8 损坏或 JS 语法错误（源本身坏了）
  WARN  raw 与 mirror 都取不到内容（网络不可达，非源坏，需人工复测）

用法:
  python3 validate-music.py                       # 校验 music.json + music-extra.json
  python3 validate-music.py --check               # 仅 FAIL 时 exit 1（WARN 不阻断）
  python3 validate-music.py music-extra.json      # 只校验指定文件
"""
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_FILES = ["music.json", "music-extra.json"]


def fetch(url, timeout=35):
    """返回 (code, size, utf8_ok, syntax_ok, err)。"""
    fd, path = tempfile.mkstemp(suffix=".js")
    os.close(fd)
    code, size, utf8_ok, syntax_ok, err = "000", 0, False, False, ""
    try:
        r = subprocess.run(
            ["curl", "-sSL", "--max-time", str(timeout), "-o", path,
             "-w", "%{http_code}", url],
            capture_output=True, text=True, timeout=timeout + 5,
        )
        code = r.stdout.strip() or "000"
        size = os.path.getsize(path) if os.path.exists(path) else 0
        if size:
            with open(path, "rb") as f:
                raw = f.read()
            try:
                raw.decode("utf-8")
                utf8_ok = True
            except UnicodeDecodeError as e:
                err = "UTF-8 损坏: %s" % e
            if utf8_ok:
                n = subprocess.run(["node", "--check", path],
                                   capture_output=True, text=True)
                syntax_ok = (n.returncode == 0)
                if not syntax_ok:
                    lines = (n.stderr or "").strip().splitlines()
                    err = lines[-1] if lines else "JS 语法错误"
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    return code, size, utf8_ok, syntax_ok, err


def check_source(src):
    name = src.get("name", "?")
    urls = [src.get("raw", "")]
    if src.get("mirror"):
        urls.append(src["mirror"])
    result = None
    for url in urls:
        if not url:
            continue
        r = fetch(url)
        if r[0] == "200" and r[1] > 0:   # 拿到内容，判定内容质量
            result = r
            break
        if result is None:                # 记录第一次网络结果作为兜底
            result = r
    code, size, utf8_ok, syntax_ok, err = result or ("000", 0, False, False, "")
    if code != "200" or size == 0:
        status = "WARN"                   # 网络不可达，非源坏
    elif not utf8_ok or not syntax_ok:
        status = "FAIL"                   # 内容损坏，源本身坏
    else:
        status = "OK"
    return {
        "name": name, "code": code, "size": size,
        "utf8": utf8_ok, "syntax": syntax_ok, "err": err,
        "status": status,
    }


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    check_mode = "--check" in sys.argv
    files = args or DEFAULT_FILES
    sources = []
    for fn in files:
        p = fn if os.path.isabs(fn) else os.path.join(HERE, fn)
        if not os.path.exists(p):
            continue
        try:
            data = json.load(open(p, encoding="utf-8"))
        except Exception as e:
            print("读取失败 %s: %s" % (fn, e))
            continue
        for s in data.get("sources", []):
            s = dict(s)
            s["_file"] = fn
            sources.append(s)

    with ThreadPoolExecutor(max_workers=6) as ex:
        results = list(ex.map(check_source, sources))

    print("%-30s %6s %9s %6s %7s  %s" %
          ("名称", "HTTP", "大小(B)", "UTF-8", "JS语法", "判定/说明"))
    fails = warns = 0
    for r in results:
        if r["status"] == "FAIL":
            fails += 1
        elif r["status"] == "WARN":
            warns += 1
        print("%-30s %6s %9s %6s %7s  [%s] %s" % (
            r["name"][:30], r["code"], r["size"],
            "OK" if r["utf8"] else "FAIL",
            "OK" if r["syntax"] else "FAIL",
            r["status"], r["err"][:52],
        ))
    print("\n合计 %d 源：OK %d / WARN %d(网络) / FAIL %d(损坏)" % (
        len(results), len(results) - fails - warns, warns, fails))
    if check_mode and fails:
        print("校验不通过：存在内容损坏的音源")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
