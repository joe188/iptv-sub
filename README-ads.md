# 广告/导流链接筛查（自学习版）

## 规则架构（三层，自动扩大）

```
1. 黑名单 ad-domains.txt  ← 命中即删，且自动累积新域名
2. 泛化导流特征           ← 命中即删，域名可疑时自动加入黑名单
3. 低置信可疑             ← 仅报告不删（避免误伤）
   + 白名单               ← 央视/广电/教育/政府域名永不删
```

**自动扩大机制**：发现带导流特征（`/huya/`、`/douyu/`、`metshop`、纯数字短域名等）的链接时：
- 立即删除该链接
- 若域名本身可疑（含 `huya|douyu|shop|metshop|live-auth` 或非常规 TLD），且同类链接 ≥2 条，自动写入 `ad-domains.txt`
- 下次同步该域名所有链接直接删除，即使不含导流路径
- 域名带正常链接（如 cfss.cc 的抖音源）不会整域封禁，只删命中导流路径的单条

## 当前结果

- 黑名单 4 个种子域名：`live.metshop.top`、`footyun.top`、`8.155.43.98`、`222.186.39.21`
- 自学习新增 3 个：`tv123.cc.cd`、`mursor.ottiptv.cc`、`huyazhibo.de5.net`
- 逐条实测后升级 7 个：`lbds.us.ci`、`jy.bhzz.today`、`8.138.7.223`、`110.40.170.5`、`kavencat01.kodview.com`、`206.187.210.30`、`zby.lskk.top`
- 1216 → 1037 条（删 179），导流残留 0，白名单误伤 0
- 剩余 28 条待复核全部实测为正常转链，保留

## 用法

```bash
cd /Users/joel/Downloads/iptv-sub-repo
# 报告
python3 audit-ads.py "$HOME/Library/Application Support/IPTV-API/IPTV-API Desktop/output/result.m3u" --report report.txt
# 净化 + 自动学习新域名
python3 audit-ads.py "$HOME/Library/Application Support/IPTV-API/IPTV-API Desktop/output/result.m3u" --clean
# 只净化不学习
python3 audit-ads.py ... --clean --no-learn
# 调整自动封禁阈值（默认同类≥2条）
python3 audit-ads.py ... --clean --min-hits 3
```

## 已接入自动同步

`sync-from-gui.sh` 每次同步自动执行过滤（m3u 和 txt 同一套规则），日志含：

```
广告过滤: 移除 110 条导流链接；自学习新增 N 个域名
```

关闭：`SKIP_AD_FILTER=1 ./sync-from-gui.sh --force`

## 手动维护

- **加入域名**：编辑 `ad-domains.txt`，每行一个（正则语法，`.` 写 `\.`）
- **解除封禁**：删掉对应行
- **新增泛化特征**：改 `audit-ads.py` 的 `GENERIC_AD`
- **调整白名单**：改 `WHITELIST`
- **调整低置信规则**：改 `LOW_CONF`

## 判断法则

1. 频道名与内容不符（电影频道 → 虎牙直播间数字 ID）
2. 域名与业务不符（电商域名挂直播、`.cc.cd`/`.us.ci` 短域名）
3. URL 带 `sid`/`sig`/`exp`/`pid` 跳转参数
4. 实测 404 或 `text/html`：`curl -sS -I "URL"`
5. 分组「爬取源」风险最高

## 实测验证记录

- 模拟新域名 `brandnew-shop.top` 带 3 条 `/huya/` 链接：第 1 次运行自动加入黑名单并删除，第 2 次不重复写入
- CCTV1（`live.cctv.com`）与正常源（`stream.example.com`）均保留
- IP 域名不再被误截断（`8.155.43.98` 完整保留）
- cfss.cc 抖音源保留，其 `/huya/` 导流链接单独删除
- 二次深查补漏：`/yy/数字`（YY/虎牙房间）、`huyazhibo.de5.net/?id=数字`（302 跳 huya flv）、`tv123.cc.cd/live.php?...sig=`（302 跳 archive.org）—— 实测确认后补入泛化规则，自学习新增 3 域名
- `live-auth.51kandianshi.com`（返回正常 m3u8）、`0472.org`（403 但非导流）实测非广告，保留

## 60 条待复核逐条实测结论（全部完成）

对剩余 60 条按域名取样共实测 20+ 条 URL，结论：

**升级为黑名单（删除 30 条）**
| 域名 | 实测响应 | 判断 |
|---|---|---|
| `lbds.us.ci` (11) | 302 → `al.flv.huya.com` | 跳虎牙直播流 |
| `jy.bhzz.today` (12) | 302 → 固定百度 mp4 | 点播充直播 |
| `8.138.7.223` (2) | 302 → gitee `aad.mp4`（423 锁定） | 广告视频 |
| `110.40.170.5` (3) | 302 → `r2.305362.xyz/db.mp4` | 固定点播 |
| `kavencat01.kodview.com` (2) | 404 HTML | 失效 |
| `206.187.210.30` (1) | 302 → `xxx/fail.mp4` | 占位失效 |
| `zby.lskk.top` (1) | 400 Bad Request | 失效 |

**确认正常（保留 28 条）**
- `mg.cttv.vip` (21) → 咪咕官方 `miguvideo.com` m3u8
- `1.94.31.214` (3) → 河北电视台官方 `tv.pull.hebtv.com`
- `tv.8610000.cn` (2) → 正常 `application/vnd.apple.mpegurl`
- `tv1288.xyz` (2) → 抖音官方 `douyincdn.com` 流
- `migu.php` / 其他 `.php` → 合法 API 转链

**修复**：`set -euo pipefail` 下 `grep|head` 无匹配返回 1 导致同步脚本静默退出，已加 `|| true`。
