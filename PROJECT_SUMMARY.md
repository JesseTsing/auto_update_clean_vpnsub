# auto_update_clean_vpnsub 项目总结（给后续模型）

> 用途：把本项目当前的设计、关键参数、数据流和注意事项一次交接给后续接手的模型/工程师。
> 代码事实以 `update_multi_sub_config.py` 为准；`README.md` 是面向使用者的说明，`update_multi_sub_config.jl` 是本地 Julia 镜像。

## 1. 项目定位

多订阅 VPN/代理节点聚合工具：

1. 拉取多个订阅（Clash YAML / Base64 / 明文分享链接）；
2. 去重并做安全基线过滤；
3. 用临时 Mihomo 内核对每个节点做真实连通探测、延迟、下载测速和多源 GeoIP 国家校验；
4. 按综合分数筛出 `filtered`，同时保留排序后的全量集合 `all`；
5. 生成 Mihomo YAML、v2rayN Base64 订阅和按国家拆分的配置；
6. 可选发布到 GitHub Gist。

核心原则（不要轻易推翻）：

- 安全基线只收紧、不放宽（协议白名单、证书校验、私网地址）；
- 筛选质量用打分制表达，不再用一长串硬阈值一票否决；
- 真正可能被劫持页冒充的“假连通”必须被硬门槛挡住；
- 历史库只保护“曾经完整通过筛选”的节点，不回退到仅可达但未通过筛选的节点。

## 2. 文件地图

| 文件 | 作用 | 备注 |
|---|---|---|
| `update_multi_sub_config.py` | 主实现（约 3200 行） | 唯一需要认真维护的版本；函数下文以此为准 |
| `README.md` | 使用说明 | 面向使用者；参数说明应与代码同步 |
| `update_multi_sub_config.jl` | Julia 镜像实现 | **被 `.gitignore` 忽略（`*.jl`）**，改了不会进 git；改评分逻辑时需手动同步 |
| `requirements.txt` | Python 依赖 | `requests`、`PyYAML` |
| `sub_node_history.json` | 本地历史库 | 订阅 URL + 节点指纹 → 历史指标；体积可达十余 MB，勿提交（查 `.gitignore`） |
| `mihomo.exe` / `mihomo` | Mihomo 内核 | 放在项目根目录自动探测，或用 `--mihomo` 指定 |
| `mihomo_filtered.yaml` / `v2rayn_filtered.txt` | 打分筛后订阅 | 实际生成物 |
| `mihomo_all.yaml` / `v2rayn_all.txt` | 全量排序订阅 | 实际生成物，上限规则见 §7 |
| `countries/` | 按国家拆分配置 | `mihomo_filtered_<CC>.yaml`、`v2rayn_filtered_<CC>.txt` |

## 3. 运行与命令

```powershell
# 首次使用：拉取订阅 + 探测 + 生成 4 份主文件（不传 --sub 时刷新历史库中订阅）
python .\update_multi_sub_config.py --sub https://example.com/sub1 --sub https://example.com/sub2

# 常用放宽/调试
python .\update_multi_sub_config.py --workers 20 --max-latency 4000 --timeout 4 --min-speed 200 -v

# 只把本地文件推 Gist（跳过拉取和测速）
$env:GITHUB_TOKEN = "your_github_token"
$env:GIST_ID = "your_gist_id"   # 留空则新建 Secret Gist
python .\update_multi_sub_config.py --push-local
```

关键环境：Windows/Linux/macOS 均可，脚本需要同目录或 PATH 中的 Mihomo 二进制。
`GITHUB_TOKEN` 存在才发布 Gist；默认走 `https://gh-proxy.com` 前缀（`--gh-proxy ""` 直连）。

## 4. 数据流（main 的处理顺序）

1. **加载历史库**（`load_history`）：按节点指纹合并重复条目（取更早的 `first_seen`、更新的 `last_filtered_ok` 及对应延迟/速度）。
2. **拉取订阅**（`fetch_and_parse_proxies`）：并发拉取、重试 `--sub-retries`（默认 3），解析 YAML `proxies:` 或 Base64/URI 列表。
3. **静态安全过滤**（`is_valid_proxy_node`）：见 §5；不通过的节点直接丢弃，不进历史合并也不进探测。
4. **去重改名**（`_proxy_fingerprint` + `_dedup_and_rename_proxies`）：指纹忽略节点名（仅连接参数），`server`/`type` 小写化、port 转 int 后 JSON 序列化；同名冲突追加后缀。
5. **畸形隔离**：用临时配置跑 `mihomo -t`，按报错行号逐个剔除内核解析不了的节点（最多循环 100 次），删除其历史条目。
6. **启动临时 Mihomo**：每 worker 一个 mixed 端口（`listeners` + `PROBE_POOL_<n>` select 组）、一个 API 端口；`rules: MATCH,REJECT` 确保只有显式选中的节点被用。
7. **逐节点探测**（`probe_single_node`，线程池 `--workers` 默认 16）：见 §6、§8 的硬门槛与打分。
8. **历史更新与合并**：见 §9。
9. **生成 filtered**（`build_final_config`）：CN/未知国家过滤、按分数排序、节点改名为可读名；
10. **生成 all**（`build_unfiltered_config`）：用 filtered 的实际写入数量决定上限，见 §7。
11. **写文件 + 可选 Gist 发布 + 按国家拆分**。

## 5. 静态安全过滤（硬规则，不要放宽）

`ALLOWED_PROXY_TYPES = {vless, vmess, trojan, ss, hysteria2, hy2, tuic, wireguard, anytls}`，且：

- `skip-cert-verify` 为真 → 剔除；
- server 为 `localhost`/私网/回环/link-local/未指定/保留/多播 IP → 剔除（域名不做 DNS 解析判断，仅字面 IP）；
- port 必须在 1–65535；
- `ss`：cipher 必须是 AEAD/SS2022 白名单（AES-GCM、ChaCha20-Poly1305、2022-blake3-*），SS2022 密码按 `:` 分段 Base64 解码后长度须为 16/32 字节；
- `vless`：必须 TLS 或 Reality（`reality-opts` 非空）；Reality `short-id` 须为长度 ≤16 的偶数位十六进制；
- `vmess`：非 TLS 时 cipher 不得为 `none`/`zero`；
- `tuic`：需 uuid；`trojan`/`hysteria2`/`hy2`：需非空 password；
- 明确剔除 `http`/`https`/`socks*`/`ssr`/`hysteria(v1)`，即使带 TLS。

用户可见的协议快捷入口（如 README 示例命令）不要改这份白名单；如要新增协议，必须同时通过 Mihomo 内核真实探测验证。

## 6. 探测与测速细节

### 6.1 探测点

默认 6 个（保留顺序与校验方式，`_validate_probe_response`）：

| URL | 校验 |
|---|---|
| `https://www.gstatic.com/generate_204` | 必须 HTTP 204（还有 googlevideo 的 generate_204 同规则） |
| `https://www.cloudflare.com/cdn-cgi/trace` | 200 且含 `loc=<CC>` 与 `ip=` |
| `https://captive.apple.com/hotspot-detect.html` | 200 且正文含 `success` |
| `https://checkip.amazonaws.com/` | 200 且正文是合法 IP |
| `https://github.com/robots.txt` | 200 且含 `user-agent` |

全部关重定向（`allow_redirects=False`）、`trust_env=False` 避免吃系统代理；每 URL 独立 `requests.Session` 并发请求，单请求超时 `--timeout`（默认 3s）。

节点级延迟取成功探测的**中位延迟**（偶数个取均值四舍五入），不是平均、不是最快。

### 6.2 下载测速

- 只有通过必过测速（见 §8 硬门槛）的节点才测速；测速失败或低于锚点**不硬淘汰**，只记 speed 分；
- 主源 `https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb`，回退源 `https://proof.ovh.net/files/10Mb.dat`、`https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.6.tar.xz`；
- 带 `Range: bytes=0-2097151`，最多读 2 MiB，少于 32 KiB 或 HTML 响应视为失败；
- 单节点总超时 `--speed-timeout` 默认 8s（建连最长 4s）；
- `--min-speed 0` 时完全跳过测速维度，权重在 probe/latency/geo 间归一化。

## 7. 参数速查（默认值）

| 参数 | 默认 | 语义（注意：多数阈值已从硬过滤改为评分锚点） |
|---|---|---|
| `--workers` | 16 | 并发探测通道数（每通道一个独立本地 mixed 端口 + select 组） |
| `--score-threshold` | 60 | 打分通过线（0–100），低于即不进 `filtered` |
| `--min-probe-ok` | 4 | probe 分锚点，不再要求“至少几个达标才算通过” |
| `--max-latency` | 1000 | latency 分锚点（ms）：中位延迟等于它时 latency 分项约 0.5 |
| `--min-speed` | 200 | speed 分锚点（KB/s）：等于它时 speed 分项 0.5；0 = 跳过测速维度 |
| `--geoip-min-agree` | 0 | geo 分满分锚点；`<=0` 表示按源总数取过半（默认 9 源 → 5） |
| `--required-probe-url` | `https://www.gstatic.com/generate_204` | 必过测速点（在探测列表内时必须成功；`""` 可关闭） |
| `--timeout` | 3.0 | 单次探测请求超时（秒） |
| `--speed-timeout` | 8.0 | 单节点下载测速总超时（秒） |
| `--probe-url` | （内置 6 个） | 可多次传入覆盖默认探测点 |
| `--geoip-url` | （内置 9 个） | 可多次传入覆盖默认 GeoIP 源 |
| `--max-nodes` | 1000 | `filtered` 上限（按分数截断）；`<=0` 不限。`all` 上限单独计算，见下 |
| `--history-ttl-days` | 3.0 | 历史节点/订阅保留天数；`<=0` 不剔除 |
| `--history-max-fails` | 2 | 历史合并允许的最大连续失败次数；`<0` 不限 |
| `--sub-retries` | 3 | 单订阅拉取重试次数 |
| `--country-out-dir` | `countries` | 按国家拆分输出目录；`""` 禁用 |

> `all` 数量规则（本轮新改，不要误读）：先生成 `filtered` 并截断到 `--max-nodes`，得到实际写入数 `final_written_count`，再令
> `all_cap = 0 if --max-nodes<=0 else max(200, final_written_count)`。
> 例：filtered 实际 80 → all 最多 200；filtered 实际 350 → all 最多 350；filtered 被顶到 1000 → all 也可能 1000；`--max-nodes 0` → 两者都不限。`all` 的排序用 `_all_rank_key`（见 §10）。

## 8. 硬门槛 vs 打分（probe_single_node 的判定顺序）

硬淘汰（直接 `return None`，不进打分）：

1. 全部探测失败（零成功）；
2. 必过测速点启用且在探测列表中、但其响应不达标（默认 gstatic 必须 204）；
3. GeoIP 国家无法确定：`geo_status == "mismatch"`，或 top 国家并列（平局），或 `top_count < min(3, 源总数)`（源数 <3 时要求全部一致）；
4. 主循环后置：国家为 CN/UN/XX（含由节点名推断后仍未知）。

> 注意：必过点当前**只要求成功响应**，不要求延迟低于 `--max-latency`；延迟已进入打分。README 里“必过且达标”的旧表述与代码不一致，以代码为准。

除硬门槛外，其余维度全部进入打分：probe 成功数、延迟、速度、GeoIP 一致性不再一票否决——低速、慢延迟、探测点不足都可能靠其他维度弥补 通过，但受 §9 弱项封顶约束。

## 9. 打分公式（`_compute_score_parts` / `_history_score`）

函数：`update_multi_sub_config.py:1177` `_compute_score_parts(...)`，纯函数（无网络/无 Mihomo），可离线单测。

### 9.1 分项定义（全部 clamp 到 [0,1]）

- **probe** = `0.5 * (ok/total) + 0.5 * min(ok/min_probe_ok, 1)`
  - 例：4/6 且锚点 4 → 0.833；6/6 → 1.0；3/6 → 0.625；1/6 → 0.208。
- **latency** = `clamp01(0.5 + 0.25 * log2(max_latency / median_latency))`
  - 锚点处 0.5；锚点的 1/2 处 0.75；1/4 处 1.0；2 倍处 0.25；4 倍处 0。
  - `max_latency <= 0` 时锚点回退为单请求超时（`timeout*1000` ms，仍 ≤0 则 1000）。
- **speed** = `clamp01(0.5 + 0.5 * log10(speed / min_speed))`（仅当 `--min-speed > 0` 且测到速度）
  - 锚点处 0.5；10 倍处 1.0；1/10 处 0.0。测速失败/`None` → 0.0。
- **geo** = `0.5 * min(top/target, 1) + 0.5 * (top/valid)`
  - `target` = `--geoip-min-agree` 锚点（`<=0` 时为过半数，默认 9 源 → 5）；`valid` 是实际返回的源数。
  - 例：5/9 → 约 0.778；9/9 → 1.0；3/3 → 0.8。

### 9.2 合成与弱项封顶

```
score = 100 * (0.30*probe + 0.30*latency + 0.25*speed + 0.15*geo)   # speed 参与时
score = 100 * (0.30*probe + 0.30*latency + 0.15*geo) / 0.75          # --min-speed 0 时归一化
if min(parts) < 0.25: score = min(score, threshold - 1)
score = round(clamp(score, 0, 100), 1)； pass = score >= threshold
```

弱项封顶是本轮最关键的设计决定：任一分项 <0.25 时总分上限被压到阈值−1，防止出现“速度极快但实际不可用”靠单维拉满通过的假阳性。改动权重/封顶线时务必保留“单维极差不能靠其他维度抵消”这一约束语义，除非用户明确要求放开。

### 9.3 锚点校准（离线实测，可复现）

| 场景 | 输入 | 得分 | 判定 |
|---|---|---|---|
| 刚踩线 | 4/6、1000ms、200KB/s、GeoIP 5/9 | 64.2 | 通过 |
| 优秀 | 6/6、250ms、2000KB/s、9/9 | 100.0 | 通过 |
| 单项极差（速度 0） | 6/6、250ms、0KB/s、9/9 | 59.0（封顶） | 不通过 |
| 单项极差（延迟 4 倍） | 6/6、4000ms、2000KB/s、9/9 | 59.0（封顶） | 不通过 |
| 整体偏弱 | 3/6、2000ms、100KB/s、GeoIP 3/3 | 47.0 | 不通过 |
| 关测速锚点 | 4/6、1000ms、跳过 speed、5/9 | 68.9 | 通过 |
| GeoIP 3/3 强节点 | 6/6、250ms、2000KB/s、3/3 | 97.0 | 通过（geo 仅 0.8） |

结论：旧硬阈值的“贴线节点”在新打分下约 64 分，默认阈值 60 可以放行；整体偏弱的节点 ~47 分被淘汰。

### 9.4 历史节点分数（`_history_score`，:1246）

历史合并节点不重新探测，其分数只用于排序/截断，不作额外门槛：

- 有 `last_score > 0`：以它为基数；
- 无：用 `_compute_score_parts` 按 probe=4/6、geo=3/3、target=5 和旧延迟/速度近似重算；
- 再乘衰减：`base * 0.92^fail_count * 0.97^age_days`，age 以 `last_filtered_ok` 计天数。

## 10. 国家识别（GeoIP）细节

- `_verify_country_multi_source`（:1105）：Cloudflare trace 结果可复用探测阶段已拿到的 `loc`，避免重复请求；其余源并发抓取，解析失败/未知国家不计入有效源。
- 返回状态：`ok`（达到 `--geoip-min-agree` 锚点）/ `low_confidence`（未达锚点但 top 严格领先，**不淘汰**，只扣 geo 分）/ `mismatch`（平局或多国冲突）/ `insufficient`（有效源不足）。
- `probe_single_node` 还会独立复核：`top == second` 或 `top < min(3, 源总数)` → 硬淘汰。注意实际代码中 `geo_top 的计算` 的比较细节：当 `geo_counts` 为空时 `geo_top=0`，必然触发下限淘汰。
- CN/UN/XX 在静态过滤、历史清理、探测后置、filtered 生成四处都会被剔除；HK/TW/MO 保留。

## 11. 历史库语义（被误读过多次，重点看这里）

`sub_node_history.json` 结构：`{version, subscriptions:{url:{first_seen,last_ok,last_attempt,fail_count}}, nodes:{fingerprint:{node, first_seen, last_ok, last_attempt, fail_count, last_filtered_ok, last_latency_ms, last_speed_kbps, last_score, last_probe_ok, last_geo_agree, country_code}}}`。

字段区别（极易混淆）：

- `last_ok`：曾经在某次尝试中“可达”（探测 reachable=true），分数没达标也会写；
- `last_filtered_ok`：曾经在完整筛选下通过（本次打分制下 = `score_pass`），历史合并只认这个；
- `fail_count`：连续失败次数，成功清零（score_pass 时清零，reachable 但分数未达标时 +1）；
- `last_score` 等是新字段；老历史文件没有这些字段时，`_history_score` 走近似重算兜底，`load_history` 合并冲突时只保留较新 `last_filtered_ok` 对应的延迟/速度（`last_score` 新旧合并策略未单独处理，改动时注意）。

合并门槛（`merge_history_valid_results`，:2314，用户明确选定的方案，不要改成扣分制）：
`last_filtered_ok` 在 TTL（默认 3 天）内 **且** `fail_count <= --history-max-fails`（默认 2）**且** 节点仍合法、国家非 CN/未知。
合并分只决定排序（且排在本次实测节点之后），不作二次淘汰。被明确否决过的方案：把 fail_count 改成仅扣分不设门槛、分档补位填充——不要在未确认时重新引入。

## 12. 输出与排序

- **filtered**（`build_final_config`，:1607）：过滤 CN/未知 → 按 `_node_score_sort_key` 排序（实测优先，其次 `-score`、延迟升、速度降、名称）→ 按 `--max-nodes` 截断。节点显示名：`[CC-国家] {lat}ms | {spd}KB/s | S{score} {原名} #{idx}`——注意 `S87` 只是**显示文本**，不是 Mihomo/YAML 的原生字段，客户端不会按它排序。
- **all**（`build_unfiltered_config`，:1859 + 主流程 `_all_rank_key`，:3072）：分层排序 0=本次分数通过（用 `_node_score_sort_key`）、1=历史曾通过（历史衰减分）、2=仅 `last_ok`、3=其余；再按 `all_cap`（§7）截断。状态统计按 `<40 / 40-49 / 50-59 / 60+` 分桶打印。
- 两种 YAML 都只做名字装饰，不改节点连接参数（除 `name` 外原样透传）。

## 13. 常见误读与排查顺序（本轮踩过的坑）

1. **“filtered 还是只有几十个”**：先分清 હતું哪一层在杀节点。用 `-v` 看单节点原因（分数未达线时 `detail_out["reason"]` 带分项），或看结尾 `[检测统计]` 的分桶与硬门槛计数。硬门槛只有 §8 四项；其余都是分数问题，先调 `--score-threshold` / 锚点，不要急着加硬过滤。
2. **“all 是不是只留 200”**：不是，公式是 `max(200, filtered实际写入数)`（§7）。若看到 all≈1000，多半是 filtered 被 `--max-nodes 1000` 顶满。
3. **“YAML 支持自定义 score 吗”**：节点名里的 `S87` 仅是装饰文本；Mihomo 没有按自定义分数排序的功能，排序全靠生成时写死的顺序。不要预期客户端重排。
4. **“看到的还是旧数量/旧文件”**：生成物时间戳若停留在旧日期（本轮检查时为 12-20），先重跑再判断；代码版本与生成物版本必须对齐看。
5. **Python 不可直接运行**：本机系统 `python` 入口可能指向微软商店占位符而无输出。用 DSH 运行时 Python：`C:\Users\Admin\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe`；无 PyYAML/requests 时 `--help` 也会失败（模块 import 在顶部），离线测纯函数需绕开整模块 import（见 §14）。
6. **git / push 状态别猜**：本轮出现过远程 push 因 `ssh.exe` 权限报错（`NtCreateDirectoryObject: 0xC0000022`）导致提交滞留本地的情形；判断版本时以 `git log --oneline -5` + `git show HEAD:<file>` 为准，并核对工作区是否真有未提交改动（`git diff` 在某些终端输出为空时，用 `git hash-object` 对比 blob 更可靠）。

## 14. 维护指引（给接手模型）

- 改评分：只动 `_compute_score_parts`（:1177）与默认常量（:43-47、:75）；保持纯函数可单测。改完做离线锚点校验（§9.3 表格可直接复现）。
- 离线测分：从源码 AST 抽取 `_compute_score_parts`/`_history_score`/`_clamp01` 三函数（需注入 `math` 与 `Any/Dict/Optional` 名字），用 DSH bundles Python（`§13.5` 的路径）执行，避免依赖整模块的第三方包。
- 改硬门槛：只允许在 `probe_single_node` 的零成功/必过点/GeoIP 下限三处调整，并同步更新 README 的特性与参数表；白名单（§5）不要动。
- 改历史：保持“门槛过滤、分数只排序”的语义（§11）；新增历史字段时注意 `load_history` 的冲突合并策略。
- 改输出上限：filtered 与 all 的数量关系只看主流程 §7 的两步（先 build_final_config 截断、再算 all_cap）；`build_unfiltered_config` 内部的 `max_nodes` 只是保险截断，传的是同一个 `all_cap`。
- Julia 镜像：`.jl` 被忽略，改 Python 后必须手动同步同名常量/函数，否则两个入口行为不一致会被误报为 bug。
- 验证：`py_compile` + `git diff --check`；有真实订阅时再跑一轮全流程看 `[检测统计]` 分桶是否符合预期（通过数显著高于旧硬过滤的几十个）。
- 不要动：协议白名单、私网/证书拦截、必过点严格 204 校验、GeoIP 平局淘汰、CN/未知剔除、历史合并的 TTL+fail 门槛。

## 15. 当前状态快照（写本文时）

- 工作区 `update_multi_sub_config.py` / `README.md` / `update_multi_sub_config.jl` 已包含打分制、弱项封顶、历史衰减分与 `all = max(200, filtered实际写入数)`；
- 本地产物（12-20 生成）与 `sub_node_history.json` 仍是旧口径，未用新逻辑重新生成，判断效果前先重跑；
- 离线公式校验通过（§9.3）；全流程真实订阅验证待做；
- `git push` 曾因环境 SSH 权限失败，接手时先核对实际远程状态再决定是否重推。
