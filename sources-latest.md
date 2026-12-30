# 最新可用源清单与质量报告（2026-12-30 实测）

统一口径：
- **LX Music**：HTTP 200 + 完整下载 + UTF-8 + `node --check` JS 语法通过。
- **TVBox 多仓**：HTTP 200 + 可解析 JSON（容错 BOM / `//` 注释 / 尾逗号）+ 非空 `urls`/`sites`。
- **电视直播**：HTTP 200 + `#EXTINF`/`,#genre#` 结构 + HLS 抽检（无 `EXT-X-ENDLIST`、PDT 不陈旧）。
- **直播质量门禁**：全量扫描 result.m3u 中 726 条去重 HLS，两轮复测剔除持续失效与冻结流。

## 一、LX Music 音源

| 清单 | 总数 | 实测 | 说明 |
|---|---:|---:|---|
| music.json（pdone 上游） | 10 | 10 OK | `qingliang` 首轮下载截断 2763B，重试 26416B `node --check` 通过（v2.1.0） |
| music-extra.json（精选补源） | 9 | 9 OK | 本次新增 3 条；Dialen v1.0.16 41.9KB 通过；六源合一改走 jsDelivr CDN |
| **合计** | **19** | **19 OK** | 无损坏源 |

### 本次新增（liuyunss/LX-source，上游每日自动真实取链检测，2026-12-28）

| 名称 | 地址 | 大小 |
|---|---|---:|
| 聚合源 juhe.js | `https://gcore.jsdelivr.net/gh/liuyunss/LX-source@master/juhe.js` | 819 KB |
| K×H 源 kh.js | `https://gcore.jsdelivr.net/gh/liuyunss/LX-source@master/kh.js` | 68 KB |
| 星尘源 xingchen.js | `https://gcore.jsdelivr.net/gh/liuyunss/LX-source@master/xingchen.js` | 76 KB |

`liuyunss` 仓库 7 个 JS 全量 7/7 语法通过；`fish-music.js`、`qingliang.js`、`dialen.js` 与现有源同质，未重复收录；`sixyin-v1.2.1.js` 含内置环境校验、上游未纳入每日检测，暂不收录。

### 拒收 / 排查

- `910j/lx-music-source` 的 `sources.json` 列 24 个音源，全部指向 `shellsec/lx-music-source`，该仓库已 404 → 0/24 可用，**不收录**。
- `moxi5445/lx-music-cloud/main/lx-cloud.js`：955KB 混淆脚本 `node --check` 失败，维持拒收。
- `hebijunge/musicfree-plugins` 的 raw.githubusercontent 路径复测 404，已切换 jsDelivr CDN（284331B 语法通过）。

## 二、电视直播源

### 线上文件（质量门禁后）

| 文件 | 大小 | 条目 |
|---|---:|---:|
| result.m3u | 208 KB | 920 频道（GUI 12-29 08:12 源，剔除 52 条实测死链/冻结流） |
| result.txt | — | 同步剔除 40 条 |
| result-lite.m3u | — | 463 条（剔除 ☘️ 地方台） |
| result-vod.m3u | 6.8 KB | 点播单列 |
| epg.gz | — | 公网 EPG，CHC影迷电影(channel=346)、CHC动作电影、CHC家庭影院 |

### 全量 HLS 质量扫描（726 条去重 m3u8）

- 一轮 + 二轮复测：675 OK / 3 瞬态恢复 / 42 持续失效 / 6 冻结流（PDT 陈旧 8–168h）。
- 冻结流：`182.91.124.224:8801/.../1063_1`（8h）、`l.cztvcloud.com/channels/lantian/SXpinghu1`（168h）、`SXqujiang1`（81.8h）。
- 持久失效按 host+频道路径生成 36 条精确规则写入 `normalize-groups.py` `DEAD_PATTERNS`，同域其他正常频道保留；`sync-from-gui.sh` 的 txt 过滤同步调用 `is_dead()`，m3u/txt 双端一致。
- 广告/错配历史封禁全部保留：`198.204.228.26`（明慕金丹医药广告整域）、`113.195.172.192:1808/hls/16`（编号漂移播风云音乐）、`hls/14` 归属已校正为 CHC家庭影院；CHC 全系连续排列于「💰央视付费频道」。

### GUI 上游订阅源（subscribe.txt，70 条）

- 57 条走 `gh.catmak.name` 代理在本机沙箱返回 403，抽测底层 GitHub 源（CCSH/IPTV live_lite.m3u 2580 条、iptv-org cn.m3u 528 条）经 `gh-proxy.com` 均可用，属代理出口限制，非源失效。
- 4 条真实失效：`zbds.org/tv/iptv4.m3u`、`live.zbds.org/tv/iptv6.m3u`（6990B HTML）；`210.245.166.84:1299/live/live.txt`、`live1.txt`（502）。
- 12 条直连源全部 OK。

### 网络新发现直播源（严格抽检后拒收）

| 源 | 实测 | 结论 |
|---|---|---|
| `zhanlala/china-iptv-smart/main/live.m3u` | 339 条；前 25 抽样 18 OK，前 100 抽样 30 OK | 30% 存活率，不加入 |
| `frankwuzp/iptv-cn/main/tv-ipv4-cmcc.m3u` | 102 条；前 25 抽样 0 OK | 全死，不加入 |
| `skyrealmus/iptv-consolidated-playlist/main/playlist.m3u` | 92 条；前 25 抽样 3 OK | 12% 存活率，不加入 |

## 三、TVBox 多仓源（tvboxmuti.json）

- 原 26 条实测 **14 OK / 12 失效**（6 条 HTML 导航页、1 条 JPEG、3 条 404、2 条 403）。
- 剔除 12 条，新增 4 条二次复测仍通过 → **18 条，全部 HTTP 200 + JSON 结构有效**。

| 新增名称 | 地址 | 实测 |
|---|---|---|
| 影视仓多仓聚合 #35 | `https://pettryi.github.io/yingshicang/multi.json` | 1.2 KB / 13 仓 |
| dte2mdj多仓订阅 #36 | `https://raw.githubusercontent.com/dte2mdj/tvbox-ysc-config/main/output/多仓订阅.json` | 1.6 KB / 10 仓（每日自动 10/10） |
| Lightconer多仓订阅 #38 | `https://raw.githubusercontent.com/Lightconer/tvbox-ysc-config/main/output/多仓订阅.json` | 1.5 KB / 9 仓 |
| 香雅情直连 #39 | `https://raw.githubusercontent.com/xyq254245/xyqonlinerule/main/XYQTVBox.json` | 24.9 KB / 48 仓 |

- 二轮复测转 404 已剔除：`牛虎多仓 tv8.json`、`pandorays 996.TV`（首轮 200，复测 404，属不稳定源）。
- 另测不收录：`牛虎精选 1.json` 404、`tvkj.top/DC.txt` 404、`南风 XC.json` 114B 非 JSON、`王二小 wex.json` 代理 502、`duomv fast.json` 403、`atomgit 恒星多仓` 非 JSON。

### 流水线质量门禁固化（sync-from-gui.sh）

- **TVBox 更新**：上游 `juhe-subhub/merged.json` 覆盖整份文件后，并发实测每条 URL，只保留 HTTP 200 + 可解析 JSON + 非空 `urls`/`sites`，再注入 7 条本地实测补充线路；杜绝 HTML/JPEG/404 混入。
- **TXT 过滤**：调用 `normalize-groups.py` 的 `is_dead()`，与 m3u 共用同一套死链/冻结/广告规则。
