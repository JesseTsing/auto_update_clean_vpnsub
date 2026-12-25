# auto_update_clean_vpnsub

多订阅 VPN/代理聚合、去重、安全基线过滤、Mihomo 真实延迟与 CDN 大文件下载测速筛选、国家自动识别与故障转移分组，以及 GitHub Gist 自动发布工具（Python 版）。

## 主要特性

- **多格式订阅并发拉取与重试**：支持 Clash YAML 与 Base64 / 明文节点 URI（`vmess`、`vless`、`trojan`、`ss` / SS2022、`hysteria2` / `hy2`、`tuic`、`socks5`、`http` / `https`），内置多线程并发与指数退避重试（`--sub-retries`，默认 `3`）。
- **严格安全基线与畸形节点隔离**：
  - 协议白名单仅保留现代加密协议（`vless`+TLS/Reality、加密 `vmess`、`trojan`、`ss` AEAD/SS2022、`hysteria2`/`hy2`、`tuic`、`wireguard`、`anytls`），无条件剔除 `http`/`https`/`socks`/`socks4`/`socks5`/`ssr`/`hysteria(v1)`（即使开启 TLS）；同时拦截**跳过证书校验**（`skip-cert-verify: true`）以及**私网 / 回环 IP**；
  - 结合 `mihomo -t` 自动隔离并剔除内核无法解析的畸形节点，避免启动失败。
- **打分制筛选 + 真实延迟 + 大文件 CDN 流式测速**：
  - 通过临时 Mihomo 内核为每个并发通道分配独立本地端口（`listeners` + `PROBE_POOL_*`），并行探测 6 个纯海外 HTTPS 地址（`gstatic.com/generate_204`、`cloudflare.com/cdn-cgi/trace`、`googlevideo.com/generate_204`、`captive.apple.com/hotspot-detect.html`、`checkip.amazonaws.com`、`github.com/robots.txt`）。`gstatic.com/generate_204` **必过**（`--required-probe-url`）仍是硬门槛，并禁用重定向、严格校验 `204` 状态码与响应特征，防止劫持页或假连通节点混入；其余维度不再一票否决，而是综合打分（0–100，`--score-threshold 60`）：`probe 30% + latency 30% + speed 25% + geo 15%`，各分项以原阈值为锚点（`--min-probe-ok 4`、`--max-latency 1000`、`--min-speed 200`、`--geoip-min-agree 0` 即 5/9），任一分项 `< 0.25` 时总分上限收紧到阈值 −1，防止单项极差被其他维度完全抵消。刚好踩线达标的节点约 62–66 分；
  - 默认主测速源为 `dl.google.com`，并配置 `proof.ovh.net` 与 `cdn.kernel.org` 作为自动回退源；携带 `Range` 头限额读取（最大 `2MB`），自动过滤 `text/html` 错误页（含伪装 `octet-stream` 的 HTML）与过小响应（`< 32KB`）。通过必过测速的节点一律测速，测速失败计 speed 0 分；`--min-speed 0` 时跳过测速维度并重新归一化其余权重。
- **多源 GeoIP 国家一致性校验、过滤与速度优先故障转移**：
  - 并发查询 9 个 GeoIP 检测源（默认 `cloudflare.com/cdn-cgi/trace`、`api.country.is`、`get.geojs.io/v1/ip/country.json`、`ipinfo.io/country`、`api.ip.sb/geoip`、`ifconfig.co/country-iso`、`ipwho.is`、`ipleak.net/json`、`api.ipquery.io`，可通过 `--geoip-url` 自定义），默认以**超过半数一致**（`--geoip-min-agree 0`，即 `5/9`）为 geo 分项满分锚点；国家改用“最低置信度”硬门槛：至少 3 个有效源、top 国家严格独大（无平局），低于 5/9 但无平局时只降低 geo 分而不直接剔除；同时保留 `HK`/`TW`/`MO`，自动剔除 `CN` 中国大陆节点与 `UN`/`XX` 无法识别国家的节点；
  - 生成 **`故障转移(速度优先)`**（`type: fallback`）及按国家划分的 **`{国家}-可用` / `{国家}-全部`**（`type: fallback`）策略组，配合 `gstatic.com/generate_204` 与 `expected-status: "204"` 屏蔽返回劫持页的假低延迟节点，当前节点失效时自动顺延切换下一个最快节点；
  - 输出配置默认开启 IPv4/IPv6 双栈全网卡监听（`bind-address: "*"`、`external-controller: ":9090"`）。
- **本地历史库、3 天保护合并与 Top-N 截断**：
  - 通过 `sub_node_history.json` 持久化订阅与节点，默认连续不可连接超过 **3 天**（`--history-ttl-days 3.0`）自动剔除；
  - `mihomo_filtered.yaml` / `v2rayn_filtered.txt` 仅合并保留 **3 天内真正通过完整筛选**（`last_filtered_ok`）且**连续失败次数 `<= 2`**（`--history-max-fails 2`，连续 3 次失败即踢出）的历史可用节点（本次实测节点优先排序），不再回退合并仅 `last_ok` 的未验证节点；
  - 通过 `--max-nodes`（默认 `1000`，`0` 不限制）按综合分数（其次延迟/速度）排名截取 filtered 前 N 名；`all` 则按分数保留前 `max(200, filtered 实际写入数量)` 个（`--max-nodes 0` 时不限量），避免节点过多导致客户端卡顿；历史合并节点的分数由上次实测分按连续失败（`×0.92^fail`）与年龄（`×0.97^days`）衰减得到，仅用于排序。
- **主配置 + 按国家拆分配置输出与 GitHub Gist 发布**：同时输出 `_filtered` 与 `_all` 的 4 份主订阅文件，并默认在 `countries/` 目录下为每个国家生成独立配置 `mihomo_filtered_<CC>.yaml` 与 `v2rayn_filtered_<CC>.txt`（`--country-out-dir`）；内置 `--gh-proxy`（默认 `https://gh-proxy.com`，支持 `GH_PROXY` 环境变量）将主配置与分国配置一并推送到 GitHub Gist（可加 `--no-gist-countries` 关闭分国上传）。

## 多平台支持

### 1. 脚本运行平台（生成端）

| 运行平台 | 最低要求 | Mihomo 内核二进制 | 说明 |
| :--- | :--- | :--- | :--- |
| **Windows** | Python 3.9+ | `mihomo.exe` | 支持自动探测脚本同目录 `mihomo.exe`，支持 `Ctrl+C` 快速清理进程 |
| **Linux** (x86_64 / ARM64) | Python 3.9+ | `mihomo` (`chmod +x mihomo`) | 适合部署在 VPS / 软路由 / GitHub Actions 定时任务中自动更新 |
| **macOS** (Apple Silicon / Intel) | Python 3.9+ | `mihomo` (`chmod +x mihomo`) | 同目录下放置对应架构 `mihomo` 即可自动识别 |

> **提示**：当 `--mihomo` 保持默认值且不在系统 `PATH` 中时，脚本会自动在脚本所在目录与当前工作目录查找 `mihomo.exe` / `mihomo`。

### 2. 客户端平台兼容性（订阅端）

| 客户端类型 | 代表客户端 | 推荐订阅文件 | 分组与自动切换支持 |
| :--- | :--- | :--- | :--- |
| **Mihomo 原生内核**（Windows / macOS / Linux / Android / iOS） | **Clash Verge Rev**、**Clash Party**、**FlClash**、**Clash Meta for Android**、**Stash** | `mihomo_filtered.yaml` | **完整支持**：原样显示 `可用组`、`故障转移(速度优先)`、国家 `fallback` 分组及 `expected-status: 204` 防假通校验 |
| **v2rayN / sing-box 内核**（Windows / Android / iOS / macOS） | **v2rayN**、**v2rayNG**、**Karing**、**Hiddify**、**Shadowrocket** | `v2rayn_filtered.txt`（或 `mihomo_filtered.yaml`） | 提取节点列表使用；节点名已按速度+延迟排序并自带 `[HK-香港] 120ms \| 800KB/s \| ...` 前缀，便于客户端按地区搜索或使用内置 Auto 测速 |

## 环境准备

1. 下载对应系统架构的 [Mihomo](https://github.com/MetaCubeX/mihomo/releases) 内核，放到项目根目录（或通过 `--mihomo` 指定路径）。
2. 安装 Python 依赖（推荐 Python 3.9+）：

```bash
pip install -r requirements.txt
```

## 常用用法

### 1. 拉取订阅、测速并生成本地配置

Windows（PowerShell）：

```powershell
python .\update_multi_sub_config.py --sub https://example.com/sub1 --sub https://example.com/sub2
```

Linux / macOS：

```bash
python3 update_multi_sub_config.py --sub https://example.com/sub1 --sub https://example.com/sub2 --mihomo ./mihomo
```

常用测速参数示例（提高并发、放宽延迟并输出逐网址明细）：

```bash
python update_multi_sub_config.py --workers 20 --max-latency 4000 --timeout 4 --min-speed 200 -v
```

### 2. 发布到 GitHub Gist

通过环境变量提供凭据（默认通过 `https://gh-proxy.com` 推送；如需直连 `api.github.com` 可传 `--gh-proxy ""`）：

**Windows (PowerShell)：**

```powershell
$env:GITHUB_TOKEN = "your_github_token"
$env:GIST_ID = "your_gist_id"   # 留空则自动新建 Secret Gist

# 仅推送本地已生成的 4 个配置文件
python .\update_multi_sub_config.py --push-local
```

**Linux / macOS (Bash/Zsh)：**

```bash
export GITHUB_TOKEN="your_github_token"
export GIST_ID="your_gist_id"   # 留空则自动新建 Secret Gist

python3 update_multi_sub_config.py --push-local
```

### 3. 管理本地历史订阅

```bash
python update_multi_sub_config.py --list-subs
python update_multi_sub_config.py --prune-failed-subs
python update_multi_sub_config.py --remove-sub "关键字或序号"
```

查看完整参数说明：

```bash
python update_multi_sub_config.py --help
```

## 默认关键参数与输出文件

### 默认关键参数

| 参数 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `--workers` | `16` | 并发检测通道数（每通道独立本地端口） |
| `--score-threshold` | `60` | 打分通过阈值（0–100；probe 30% + latency 30% + speed 25% + geo 15%，任一分项 `<0.25` 时总分上限阈值−1） |
| `--max-latency` | `1000` | 延迟评分锚点（ms，中位延迟等于此值时 latency 分项约 0.5） |
| `--timeout` | `3.0` | 单次网址探测超时（秒） |
| `--min-probe-ok` | `4` | probe 分满分锚点：成功探测数达到此值时 probe 分达标部分计满 |
| `--required-probe-url` | `https://www.gstatic.com/generate_204` | 必过探测网址（严格 HTTP `204`，`""` 禁用；硬门槛） |
| `--min-speed` | `200.0` | 下载速度评分锚点（KB/s，实测等于此值时 speed 分项 0.5；`0` 跳过测速并归一化权重） |
| `--speed-timeout` | `8.0` | 下载测速总超时（秒，单节点上限读取 2MB） |
| `--geoip-min-agree` | `0` | Geo 分满分锚点（`<= 0` 表示超过半数一致，默认 `5/9`；国家硬门槛为至少 3 源且 top 严格独大） |
| `--history-ttl-days` | `3.0` | 历史节点/订阅连续不可连接保留天数（`<= 0` 不淘汰） |
| `--history-max-fails` | `2` | 历史节点合并进 `filtered` 允许的最大连续失败次数（`< 0` 不限制） |
| `--max-nodes` | `1000` | `filtered` 排名靠前的节点上限；`all` 为 `max(200, filtered 实际写入数量)`（`0` 不限量） |
| `--country-out-dir` | `countries` | 按国家拆分输出 `mihomo_filtered_<CC>.yaml` 与 `v2rayn_filtered_<CC>.txt` 的目录（`""` 禁用） |
| `--gh-proxy` | `https://gh-proxy.com` | Gist 推送代理前缀（`""` 为直连） |
| `--no-gist-countries` | `false` | 推送 Gist 时跳过分国配置文件 |

### 默认输出文件

| 文件名 | 说明 |
| :--- | :--- |
| `mihomo_filtered.yaml` | 过滤后安全可用节点 Mihomo 配置（含 `fallback` 国家分组与 3 天历史保护） |
| `v2rayn_filtered.txt` | 过滤后安全可用节点 v2rayN Base64 订阅 |
| `mihomo_all.yaml` | 过滤前历史全量安全节点 Mihomo 配置（按可用度与速度排名截取前 N 名） |
| `v2rayn_all.txt` | 过滤前历史全量安全节点 v2rayN Base64 订阅 |
| `countries/mihomo_filtered_<CC>.yaml` | 按国家拆分的独立 Mihomo 配置文件（随主流程及 `--push-local` 一并上传 Gist） |
| `countries/v2rayn_filtered_<CC>.txt` | 按国家拆分的独立 v2rayN Base64 订阅文件（随主流程及 `--push-local` 一并上传 Gist） |
