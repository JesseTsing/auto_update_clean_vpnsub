# auto_update_clean_vpnsub

多订阅 VPN/代理聚合、去重、Mihomo 真实延迟与下载测速筛选、国家自动识别分组及 GitHub Gist 自动发布工具（Python 版）。

## 主要特性

- **多格式订阅并发拉取与重试**：支持 Clash YAML 与 Base64 / 明文节点 URI（`vmess`、`vless`、`trojan`、`ss` / SS2022、`hysteria2` / `hy2`、`tuic`、`socks5`、`http` / `https`），内置多线程并发与指数退避重试（`--sub-retries`）。
- **畸形节点拦截与隔离**：静态校验 + `mihomo -t` 自动剔除无效节点，避免内核启动失败。
- **真实延迟 + 下载速度测速**：通过临时 Mihomo 内核为每个并发通道分配独立端口（`listeners` + `PROBE_POOL_*`），并行探测多个目标网址（任一达标即可），并可选进行流式下载测速（`--min-speed`）。
- **自动剔除中国节点与国家分组**：自动识别出口 IP 与节点名称所属国家/地区（保留 `HK`/`TW`/`MO`，自动剔除 `CN` 节点），生成按国家分类的测速组与手动选择组。
- **本地历史库与自动淘汰**：通过 `sub_node_history.json` 持久化订阅与节点，默认连续不可连接超过 **3 天**（`--history-ttl-days`）自动剔除；同时 `mihomo_filtered.yaml` / `v2rayn_filtered.txt` 会合并保留 3 天内曾测试通过的历史可用节点，避免因瞬时网络抖动误删可用服务器（并提供 `--list-subs`、`--remove-sub`、`--prune-failed-subs`、`--clear-subs` 管理历史订阅）。
- **4 份产物输出与 GitHub Gist 发布**：同时生成过滤后可用节点与过滤前全量节点的 Mihomo YAML / v2rayN Base64 订阅，支持 `--max-nodes` 按速度与延迟综合排名截断（默认各保留前 **1000** 个节点，设为 `0` 不限制，避免客户端节点过多卡顿），支持通过 `--gh-proxy`（默认 `https://gh-proxy.com`）推送到 GitHub Gist。

## 环境准备

1. 准备 `mihomo`（Windows 下为 `mihomo.exe`）内核可执行文件，放在项目根目录或通过 `--mihomo` 指定路径。
2. 安装 Python 依赖（推荐 Python 3.9+）：

```bash
pip install -r requirements.txt
```

## 常用用法

### 1. 拉取订阅、测速并生成本地配置

```bash
python update_multi_sub_config.py --sub https://example.com/sub1 --sub https://example.com/sub2 --mihomo ./mihomo.exe
```

常用测速参数示例（放宽延迟与速度门槛并输出详细测速日志）：

```bash
python update_multi_sub_config.py --mihomo ./mihomo.exe --workers 16 --max-latency 4000 --timeout 6 --min-speed 200 -v
```

### 2. 发布到 GitHub Gist

通过环境变量提供凭据（如需直连 `api.github.com` 可传 `--gh-proxy ""`）：

```powershell
$env:GITHUB_TOKEN = "your_github_token"
$env:GIST_ID = "your_gist_id"   # 留空则自动新建 Secret Gist

# 仅推送本地已生成的 4 个配置文件
python update_multi_sub_config.py --push-local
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

## 默认输出文件

| 文件名 | 说明 |
| :--- | :--- |
| `mihomo_filtered.yaml` | 过滤后可用节点 Mihomo 配置 |
| `v2rayn_filtered.txt` | 过滤后可用节点 v2rayN Base64 订阅 |
| `mihomo_all.yaml` | 过滤前历史全量节点 Mihomo 配置 |
| `v2rayn_all.txt` | 过滤前历史全量节点 v2rayN Base64 订阅 |
