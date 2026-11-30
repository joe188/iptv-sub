# 结果自动上传覆盖（GUI → GitHub Pages）

## 原理

```
IPTV-API GUI 更新
  → 写出 ~/Library/Application Support/IPTV-API/IPTV-API Desktop/output/result.m3u|txt
  → sync-from-gui.sh 检测文件时间戳/大小变化
  → 复制并替换公网 EPG 地址
  → git commit + push 到 joe188/iptv-sub
  → GitHub Pages 1-2 分钟后更新（订阅地址不变）
```

认证：SSH 密钥（`~/.ssh/id_ed25519`），已加入 GitHub 账号 joe188，实测可用。

## 用法

### 方式 1：一键脚本（最简单）

GUI 更新完成后，双击：

```
/Users/joel/Downloads/iptv-sub-repo/一键更新订阅.command
```

或终端执行：

```bash
/Users/joel/Downloads/iptv-sub-repo/sync-from-gui.sh
```

脚本只在 GUI 结果变化时提交；无变化自动跳过，不产生空提交。

### 方式 2：真正自动（定时守护）

当前会话环境无法注册 launchd/cron，需在**你自己的终端**里执行一次：

```bash
cp /Users/joel/Downloads/iptv-sub-repo/com.joel.iptv-sub-sync.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.joel.iptv-sub-sync.plist
```

之后每 5 分钟自动检查一次，登录时也会跑一次。

管理命令：

```bash
launchctl list | grep iptv-sub-sync          # 查看状态
launchctl unload ~/Library/LaunchAgents/com.joel.iptv-sub-sync.plist   # 停止
launchctl load ~/Library/LaunchAgents/com.joel.iptv-sub-sync.plist     # 恢复
```

plist 的 `StartInterval` 默认 300 秒，可自行改小（如 60）。

### 方式 3：GUI 定时更新 + 自动同步联动

GUI 的 `config.ini` 已支持定时更新（`timing_update` / `interval`）。可开启 GUI 定时更新，再用方式 2 的守护脚本自动同步，实现全自动。

## 关键细节

- **EPG 内网地址**：GUI 生成的 `x-tvg-url` 是 `http://192.168.x.x:8080/epg/epg.gz`，线上不可达。脚本自动替换为 `https://guovin.github.io/iptv-api/epg.gz`。如需改，运行时加环境变量：

  ```bash
  EPG_URL="https://你的EPG地址/epg.gz" ./sync-from-gui.sh
  ```

- **强制推送**：时间戳没变但想重推：

  ```bash
  ./sync-from-gui.sh --force
  ```

- **预演不推送**：

  ```bash
  ./sync-from-gui.sh --dry-run
  ```

- **日志**：`/Users/joel/Downloads/iptv-sub-repo/.sync.log`

- **不同步 hls/ipv4/ipv6 子目录**，只同步稳定的 `result.m3u` / `result.txt`。

## 当前状态

- 已推送 commit `5dffa2f`：1216 频道，更新时间 2026-11-30 12:18:28
- 线上已验证：`https://joe188.github.io/iptv-sub/result.m3u` 返回 1216 条
- 订阅地址始终不变：`https://joe188.github.io/iptv-sub/result.m3u`
