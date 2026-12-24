# 最新可用源清单（2026-12-24 实测）

实测口径：HTTP 200 + 完整下载 + UTF-8 + JS 语法（`node --check`）/ JSON 结构 / M3U 频道数校验。

## 一、LX Music 音源

| 清单 | 总数 | OK | 失效 | 说明 |
|---|---:|---:|---:|---|
| music.json（pdone 上游） | 18 | 18 | 0 | 修复 `site` 404 后 |
| music-extra.json（精选补源） | 6 | 6 | 0 | 新增 2 条 |
| **合计** | **24** | **24** | **0** | 严格校验通过 |

### 本次新增（严格校验通过）

| 名称 | 地址 | 大小 | 说明 |
|---|---|---:|---|
| Dialen音源（实测验真） | `https://raw.githubusercontent.com/dialen2/lx-music-source/main/lx-source.js` | 37.9 KB | 2026-12-23 v1.0.14；五平台多线回退 + 链接验真，不写死密钥 |
| 六源合一（hebijunge） | `https://raw.githubusercontent.com/hebijunge/musicfree-plugins/master/plugins/lx.plugin.js` | 280 KB | 官方五源 + 改版汽水源 qs 合一；同仓另有 MusicFree/Ceru/Baka 订阅 |

### 剔除 / 拒绝收录

| 源 | 状态 | 原因 |
|---|---|---|
| `site`（pdone 上游） | 404 | 上游目录仅 `data.js`/`src`，无 `latest.js`；已修 `refresh-music.py` 增加 GET 探测 |
| 落雪云更新 `moxi5445/lx-music-cloud/main/lx-cloud.js` | JS 语法错误 | 955 KB 混淆脚本 `node --check` 失败，按既有校验标准拒收 |

### MusicFree 订阅（另生态，非 LX 协议）

- `https://edgeone.gh-proxy.org/https://raw.githubusercontent.com/hebijunge/musicfree-plugins/master/sub/padao/main.json`（58 插件；另 `dj.json` / `radio.json` / `music.json` / `all.json`）

## 二、电视直播源

### 仓库现有线上文件（全部 HTTP 200）

| 文件 | 大小 | 条目 |
|---|---:|---:|
| result.m3u | 232 KB | 946 频道（12-18 GUI 源，12-22 同步） |
| result.txt | 102 KB | 同上 |
| result-lite.m3u | 105 KB | 精简版 |
| result-vod.m3u | 6.8 KB | 点播 |
| nba.m3u | 2.6 KB | NBA |

### 上游订阅源（subscribe.txt，12-24 07:56 自动同步）

- 共 70 条，实测 **66 条可用**（另有 2 条 403、1 条 404、1 条空返回）
- 失效清单：
  - `http://tvv.tw/github.com/fafa002/yf2025/raw/main/yiyifafa.txt`（403）
  - `https://gh.catmak.name/https://raw.githubusercontent.com/alantang1977/jtv/refs/heads/main/网络收集.txt`（403）
  - `https://gh.catmak.name/https://raw.githubusercontent.com/aiyakuaile/easy_tv_live/refs/heads/main/temp`（404）
  - `https://gh.catmak.name/https://raw.githubusercontent.com/JE668/get-m3u/main/output/source-...`（空）

### 本次网络新发现（严格校验通过，可加入订阅源）

| 名称 | 地址 | 实测 |
|---|---|---|
| CCSH/IPTV 完整版 | `https://raw.githubusercontent.com/CCSH/IPTV/refs/heads/main/live.m3u` | 200 · 1.49 MB · 5236 EXTINF |
| CCSH/IPTV 精简版 | `https://raw.githubusercontent.com/CCSH/IPTV/refs/heads/main/live_lite.m3u` | 200 · 732 KB · 2721 EXTINF（已在 subscribe.txt） |
| CCSH EPG | `https://raw.githubusercontent.com/CCSH/IPTV/refs/heads/main/e.xml.gz` | 200 · gzip 有效 |
| Guovin 官方发布 | `https://github.com/Guovin/iptv-api/releases/download/playlist-latest/result.m3u` | 200 · 263 KB · 1134 EXTINF |
| 牛虎直播 | `https://raw.githubusercontent.com/niubihu1/tvbox/main/live.txt` | 200 · 180 KB · 2010 行 |

## 三、TVBox 多仓源（tvboxmuti.json）

- 共 29 条（原 26 条实测 25 可用，仅 Lightconer #29 403；新增 3 条全部通过）
- 新增：

| 名称 | 地址 | 实测 |
|---|---|---|
| 牛虎精选 #33 | `https://raw.githubusercontent.com/niubihu1/tvbox/main/1.json` | 200 · 99 KB · 198 站，10 项门禁 |
| 牛虎多仓 #34 | `https://raw.githubusercontent.com/niubihu1/tvbox/main/tv8.json` | 200 · 4.4 KB · 16 仓 |
| 影视仓多仓聚合 #35 | `https://pettryi.github.io/yingshicang/multi.json` | 200 · 1.2 KB · 13 仓 |

- 失效：Lightconer多仓 #29（`https://gh.catmak.name/https://raw.githubusercontent.com/Lightconer/tvbox-ysc-config/main/output/多仓订阅.json`）→ 403

## 四、本次代码修复

- `refresh-music.py`：上游目录机械拼接 `latest.js` 导致 `site` 404。新增 `has_latest()` 用 GET 读取前 64 字节探测（HEAD 会被 raw.githubusercontent.com 误判），仅收录真实存在的 `latest.js`。
