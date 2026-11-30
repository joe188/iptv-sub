# 广告/导流链接筛查

## 本次扫描结果

对 GUI 最新结果（1216 条，2026-11-30 12:18:28）扫描：**202 条可疑**。

| 规则 | 命中数 | 判断 |
|---|---|---|
| `/huya/` 虎牙转链 | 107 | 高置信广告导流 |
| metshop.top 电商域名挂直播 | 59 | 高置信（实测 404） |
| footyun.top | 29 | 高 |
| huyazhibo.de5.net | 17 | 高 |
| tv123.cc.cd 短链 | 15 | 高（带 sid/sig/exp 跳转参数） |
| bhzz.today | 12 | 高 |
| lbds.us.ci | 11 | 高 |
| migu.php 咪咕跳转页 | 21 | 中（可能是正常咪咕源） |
| .php/.html 非流后缀 | 64 | 低（部分为合法转链，需复核） |

## 怎么用

### 1. 只生成报告（不改文件）

```bash
cd /Users/joel/Downloads/iptv-sub-repo
python3 audit-ads.py "$HOME/Library/Application Support/IPTV-API/IPTV-API Desktop/output/result.m3u" --report report.txt
```

输出：分类统计 + 每条的行号、频道名、URL、命中原因。

### 2. 生成净化版

```bash
python3 audit-ads.py "$HOME/Library/Application Support/IPTV-API/IPTV-API Desktop/output/result.m3u" --clean
```

生成同目录 `result.clean.m3u`（本次 1216 → 1014 条）。

### 3. 自定义规则

编辑 `audit-ads.py` 顶部三个列表：

- `SUSPICIOUS_DOMAIN`：确认的广告域名/路径（正则）
- `AD_NAME_WORDS`：频道名推广关键词
- `NON_STREAM_EXT`：非流后缀（默认 php/html）

发现新的广告域名，加进去即可。

## 集成到自动同步（可选）

当前 `sync-from-gui.sh` 只复制结果，未过滤。要启用自动过滤，在脚本的复制段后面加：

```bash
python3 "$REPO_DIR/audit-ads.py" "$REPO_DIR/result.m3u" --clean >/dev/null 2>&1 || true
if [ -f "${REPO_DIR/result.m3u/result.clean.m3u}" ]; then
  mv "${REPO_DIR/result.m3u/result.clean.m3u}" "$REPO_DIR/result.m3u"
fi
```

注意：这会把 202 条全部移除，含 64 条低置信的 `.php` 转链。建议先审 `report.txt` 再决定是否启用。

## 判断广告链接的经验法则

1. **频道名与内容不符**：电影频道指向 `huya/数字`（虎牙直播间）
2. **域名与业务不符**：电商域名 `metshop.top` 挂直播；短域名 `.cc.cd` / `.us.ci`
3. **URL 带跳转参数**：`sid`、`sig`、`exp`、`pid`、`rid` 且域名陌生
4. **实测返回 404 / HTML**：直播流应返回 m3u8 文本或视频流，不是网页
5. **后缀非流**：`.php` / `.html` 需复核（可能是合法 API 转链）
6. **分组异常**：`爬取源` 分组里混入的转链风险最高

## 快速实测单条

```bash
curl -sS -I "URL" | head -12
```

- 返回 `content-type: application/vnd.apple.mpegurl` 或 `audio/mpegurl` → 正常
- 返回 `text/html` / `404` / 跳转页 → 广告或失效
