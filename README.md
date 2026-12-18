# VentilatingAI 0.9.1

> **执行逻辑链**
>
> `家庭节点仅出站连协调器` → `协调器用固定公钥互认` → `客户端签名并加密提交文本任务` → `Worker 本地执行（P1 时可见分片明文）` → `三方多数摘要校验` → `按获胜结果结算点数/信誉` → `客户端解密并本地还原`
>
> ```mermaid
> flowchart LR
>   N[家庭节点\n出站长轮询] -->|注册/领取| C[协调器 peer\nEd25519 pin互认]
>   U[客户端\n设备绑定身份] -->|P1显式确认\n签名+加密| C
>   C -->|仅密文任务| N
>   N -->|签名结果| C
>   C -->|抽查验证后结算| L[本地签名账本\n积分与信誉]
>   C -->|结果密文| U
> ```

个人自托管节点与文本问答的实验性实现。点数不可转让、不能提现、不上链。**P1 执行期间 Worker 会看到明文；不适合敏感数据或公网生产。**

## v0.9.1 受控实验测试网：状态、前置条件与加入方法

v0.9.1 已发布，但**本项目目前没有公开可加入的测试网**：仓库不提供可用的真实 seed 地址、指纹、报名入口或测试窗口。以下是测试网开放后供项目方和参与者执行的清单；示例域名、ID、指纹均为占位符，不能直接连接。不要自行把本地 demo 当成公网测试网。

### 开放前项目方必须准备

1. **种子协调器**：至少一台稳定、可从公网访问的 Coordinator（建议由不同运营方提供主备 seed），真实 DNS、有效 TLS、持久磁盘、受保护的身份密钥和加密备份、监控及恢复演练。公开 HTTPS URL、Coordinator ID 和 SHA-256 指纹；指纹必须经独立可信渠道分发，不能仅从首次连接获得。
2. **首批独立参与者**：组织至少 10 位互不隶属的 Worker 运营者，使用不同主机和网络路径；准备至少 3 条独立客户端任务/结算路径。一个人或一台主机上的多个身份不计作独立节点。明确测试负责人、主备值班、支持/事故渠道、测试时间和停止条件。
3. **测试材料和政策**：发布经独立渠道核验的 pinned seed 文件、批准的 v0.9.1 安装包与 `SHA256SUMS`、支持的平台/依赖、测试条款、隐私与保留期限、申诉/滥用联系渠道、合成数据要求，以及有日期的重置和清理计划。测试点数没有货币价值；不得提交真实个人信息、机密或业务数据。
4. **TEE 专项实验的额外条件**：如要验证 TEE，项目方还须提供实际受支持的 TEE 硬件与固件/运行时、可验证的厂商证明信任根和撤销/更新策略、测量过的推理镜像及密钥释放路径，并安排独立安全审查。当前版本没有 TEE 执行器；普通 Worker 或模拟证明不构成 TEE 实测。无此硬件时只能做非 TEE 测试，不得宣称通过 1.0 的 TEE 门槛。

### 运营方加入步骤（测试网正式开放后）

1. 从 [v0.9.1 Release](https://github.com/Limkco/VentilatingAi/releases/tag/v0.9.1) 下载 wheel 和 `SHA256SUMS`，并通过项目方公布的可信发布渠道核对发布版本：
   ```bash
   curl -fLO https://github.com/Limkco/VentilatingAi/releases/download/v0.9.1/ventilatingai-0.9.1-py3-none-any.whl
   curl -fLO https://github.com/Limkco/VentilatingAi/releases/download/v0.9.1/SHA256SUMS
   grep '  ventilatingai-0.9.1-py3-none-any.whl$' SHA256SUMS | sha256sum -c -
   ```
2. 从项目方通过**独立可信渠道**取得真实 `seeds.txt`。每行格式如下；以下值仅为示例占位符：
   ```text
   https://seed.example.net:8443 coord-example sha256:<64-hex-fingerprint>
   ```
   确认 URL、Coordinator ID 和指纹与项目方单独发布的信息一致；如使用私有 CA，另行取得并核验 CA 文件。
3. 安装发布 wheel 并启动 Worker（Linux/macOS 示例）：
   ```bash
   python3 -m venv .venv
   . .venv/bin/activate
   python -m pip install --upgrade pip
   python -m pip install ./ventilatingai-0.9.1-py3-none-any.whl
   python -m ventilating_ai.node --seeds-file "$HOME/seeds.txt" \
     --worker-id my-test-worker --data-dir "$HOME/.vai/nodes" --lang zh --plain
   ```
   使用真实模型需先按模型提供方说明安装并启动 Ollama，再传入 `--ollama-model <已安装模型标签>`；不提供模型时程序会明确使用 placeholder，不能算作真实推理测试。若为私有 CA，请增加 `--ca-cert /path/to/verified-ca.pem`。
4. 仅使用项目方指定的合成任务完成注册、心跳、执行与结算验证；按项目方事故渠道报告版本、操作系统、脱敏日志和可复现步骤。不要公开 Worker 私钥、完整 IP、任务明文或个人信息。

**TEE、共识和独立跨网络验证仍未完成。** Loopback demo、同一主机多身份、CI 通过或普通 TLS 均不能替代这些真实条件。完整 Coordinator 主机准备、TLS、systemd、备份和监控步骤见 [`docs/coordinator-deployment.md`](docs/coordinator-deployment.md)；招募、值班、故障处理和清理清单见 [`docs/testnet-operations.md`](docs/testnet-operations.md)；整体现状与 1.0 硬门槛见 [`docs/project-status.md`](docs/project-status.md)。

## 快速开始（Docker Compose）

> **醒目安全警告：开发 faucet 会凭空生成演示点数。** `scripts/start_federation.sh` 和 `scripts/demo_federation.sh` 是本地教程/demo 例外，会默认打开 faucet；它们不是生产启动方式。生产部署必须设置 `VAI_ALLOW_DEV_FAUCET=0`。直接 Compose 的默认值为 `0`，Coordinator 无环境变量时也默认关闭，并会在启动日志明确显示状态。公网运行前必须使用 TLS；当前 Worker 执行时可见任务明文。

需要 Docker Compose v2、Python 3.10+。在仓库根目录，先准备主机侧客户端环境：

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
export PYTHONPATH="$PWD/src"
```

启动双协调器和三个 Worker（一条命令；满足每任务三方多数校验的最低节点数）：

```bash
./scripts/start_federation.sh
```

启动脚本在 Docker 命名卷中分别生成协调器签名密钥，读取 SHA-256 指纹并生成互相固定的 `deploy/runtime/` 配置，然后启动 Compose。此教程启动器默认将 `VAI_ALLOW_DEV_FAUCET=1` 以便本机演示；直接运行 Compose 默认关闭 faucet，生产环境也应保持 `VAI_ALLOW_DEV_FAUCET=0`。首次本地演示可发放开发额度（**仅显式开启的开发 faucet，不是正式发行方式**）：

```bash
python -m ventilating_ai.client --coordinator http://127.0.0.1:8787 \
  --seeds-file deploy/runtime/host-seeds.txt grant-demo --owner alice --amount 10
```

随后运行一次问答并在同一命令结果中查看余额和执行者信誉：

```bash
python -m ventilating_ai.client --coordinator http://127.0.0.1:8787 \
  --seeds-file deploy/runtime/host-seeds.txt ask --owner alice \
  --privacy-mode worker-visible --prompt "解释去中心化 AI。"
```

`worker-visible` 是明确的 P1 确认：Worker 在推理时能够读到输入。正式点数只能由已验证完成的任务产生；开发 faucet 在生产配置中默认关闭。

查看用户余额、节点信誉/状态或节点获点余额：`balance --owner alice`、`workers`、`worker-balance --owner alice --worker-id worker-a`（这些子命令前同样传入上面的 `--coordinator` 和 `--seeds-file` 全局参数）。关闭容器但保留数据卷：`docker compose down`；慎用 `-v`，它会删除卷内余额和协调器密钥。运行两协调器结算演示：`./scripts/demo_federation.sh`。

> 当前执行环境没有 Docker，因此 Compose 启动与两容器演示未实际运行；只验证了 Compose YAML 格式。真实部署请使用有效 TLS 证书、可互通的 HTTPS URL 和安全备份的协调器身份密钥。

## 一键安装家庭节点

节点安装器会检查 Python/Git、校验运营方提供的 pinned seed 文件、创建隔离虚拟环境和节点身份密钥、检测本机 Ollama，然后连接 Coordinator 注册并启动节点。安装命令**必须使用你通过可信渠道取得的 seeds 文件**（每行 `URL COORDINATOR_ID SHA256_FINGERPRINT`）；切勿从未验证的网络端点盲信任指纹。密钥和状态保存在用户目录：Linux/macOS `~/.local/share/ventilatingai`，Windows `%LOCALAPPDATA%\VentilatingAI`。

Linux/macOS（需 Python 3.10+、Git、curl；Ollama 可选）：

```bash
curl -fsSL https://raw.githubusercontent.com/Limkco/VentilatingAi/main/scripts/install_node.sh | bash -s -- --seeds-file "$HOME/seeds.txt" --worker-id my-node --ollama-model qwen2.5:3b
```

不使用模型时可省略 `--ollama-model`，节点会标明 placeholder 回退，不会冒充真实推理。运行中的节点面板仅监听本机 `http://127.0.0.1:8765/`，显示完成任务数、点数余额和信誉变化。

Windows PowerShell（先安装 Git for Windows 和 Python 3.10+）：

```powershell
Invoke-WebRequest https://raw.githubusercontent.com/Limkco/VentilatingAi/main/scripts/install_node.ps1 -OutFile "$env:TEMP\vai-install.ps1"; & "$env:TEMP\vai-install.ps1" -SeedsFile "$HOME\seeds.txt" -WorkerId my-node -OllamaModel qwen2.5:3b
```

macOS/Linux 可直接使用 bash 安装脚本；Windows 使用 PowerShell 版本。安装器在加入网络前验证 seed 指纹格式，但用户仍应通过独立可信渠道核对 seed 文件内容。家庭节点只需出站网络，不需开放入站端口。公网 Coordinator 应使用 HTTPS 与有效证书。

## 公共网络健康

`GET /v1/network/health` 无需身份认证，只返回匿名在线节点数、近 24 小时任务完成率及聚合计数；不含任务 ID、账户/节点 ID、提示词或结果。任务成功率是此 Coordinator 数据库范围内的聚合视图，不是全网共识指标。

## 常用任务模板

客户端 `ask` 提供翻译、摘要和代码解释快捷模板：

```bash
python -m ventilating_ai.client --coordinator https://coord.example --seeds-file seeds.txt ask --owner alice --privacy-mode worker-visible --template translate --target-language Japanese --text "Hello, world"
python -m ventilating_ai.client --coordinator https://coord.example --seeds-file seeds.txt ask --owner alice --privacy-mode worker-visible --template summarize --text "长文内容…"
python -m ventilating_ai.client --coordinator https://coord.example --seeds-file seeds.txt ask --owner alice --privacy-mode worker-visible --template explain-code --text 'print("hello")'
```

## 家庭宽带节点如何加入（NAT 友好）

家庭节点**不需要公网 IP、不开放入站端口、不做路由器端口转发**。只需能主动访问协调器的 HTTPS 地址：

1. 管理员提供已核对指纹的 `seeds.txt`，每行格式为 `https://协调器域名:端口 coordinator-id sha256:64位十六进制指纹`。
2. 节点主机安装 Python 依赖后启动：
   ```bash
   export PYTHONPATH=/path/to/VentilatingAi/src
   python -m ventilating_ai.node --worker-id my-home-node \
     --seeds-file /path/to/seeds.txt --ca-cert /path/to/ca.pem
   ```
3. 节点通过出站请求完成签名注册、心跳和有界长轮询领取任务；结果也通过出站连接提交。关闭进程即可退出。

Coordinator seeds/peer 配置文件每行必须含 URL、协调器 ID 与 Ed25519 公钥 SHA-256 指纹。获取某协调器本机指纹：`python -m ventilating_ai.coordinator --coordinator-id coord-a --data-dir .vai/coord-a --show-federation-fingerprint`。将公钥指纹通过可信的独立渠道核对；不能从刚刚连接的同一不可信网络“盲信任首次密钥”。远程 URL 的客户端/节点种子同样要求指纹。公网部署必须启用 TLS：公钥固定可识别协调器身份，但不加密 HTTP，也不认证普通 API 响应。

## 联邦身份和抗女巫规则

- 每个协调器持有独立 Ed25519 私钥；联邦请求签名覆盖 HTTP 方法、路径、时间、nonce 和请求体摘要。接收协调器仅接受 peer 配置中 ID/公钥指纹匹配的签名，并拒绝重放 nonce。共享 HMAC token 已移除。
- 节点和客户端在注册时用身份密钥与设备密钥双签绑定；同一协调器内，一个设备密钥在同一角色最多绑定一个身份，身份不可无声换设备。客户端和节点应备份/迁移身份密钥与 `.device` 设备密钥；没有密钥恢复机制。
- 每个来源 IP、每种身份角色，每小时最多注册 5 个新身份。此限制适用于反复创建身份的轻量成本，并非物理设备证明；多公网 IP、密钥重置或分布式代理仍可能绕过。
- 已注册客户端可查询 Worker 的公开信誉和点数余额（用于核对服务奖励）；客户端自己的账户余额仍只能由该 owner 身份读取。
- Worker 初始信誉为 0；低信誉最多 1 个并发任务、每小时最多 3 个完成任务。信誉达到 0.5 后最多 3 并发/10 单每小时，达到 1 后最多 25 单每小时。默认高可信 P1 要求 3 个不同 Worker 对每个任务独立执行；至少 2/3 结果摘要一致即按多数结果结算。每个 Worker 最多获 1 点；多数获点、少数派不获点且信誉下调，escrow 差额退款；无多数全额退款。每任务托管 3 点，净花费通常 2 点、全体一致时最多 3 点；长文本分成多个任务，成本最高为每片 3 点。客户端为同一请求的片段预留不重叠 Worker 组，需至少 `3 × 片段数` 个在线节点，否则发送前失败。多数一致不保证结果正确。
- `grant-demo` 只在开发模式 `--allow-dev-faucet` 开启时造演示额度，生产协调器默认关闭；生产没有管理接口可凭空发行点数。
- 设备密钥绑定不是可信硬件证明；真实物理设备唯一性、抗代理池/Sybil 的强保证仍需硬件背书、费用/押金或人工外部信任机制，本版本不提供。

## 隐私、安全和故障边界

- **P1 `worker-visible`**：CLI 每次提交必须显式指定。任务通过 RSA-OAEP 封装 AES-256-GCM 密钥，保护传输和存储；默认每任务三方多数执行。长提示词可客户端切片，片段由不重叠的 Worker 组处理，单个 Worker 在一次请求中最多看到一个片段；至少需要 `3 × 片段数` 个不同在线 Worker。使用 `--redact-sensitive` 可本地替换常见邮箱、电话、格式化身份证号、Luhn 银行卡号及部分地址/密钥格式并在本地还原；固定测试样例漏检率为 20%（仅该 10 条 fixture），这不是通用 DLP，必须人工检查。分片结果在客户端本地保序合并，可选 loopback Ollama 做语义合成，绝不上传合并内容。
- **P2 `confidential`**：证明校验已接入任务准入；只派给本地具有新鲜有效 attestation 且 measurement 在白名单内的 Worker。**这只证明准入检查，不提供 enclave 执行**：当前 Worker 对真实 confidential 任务在解密前失败关闭，可能超时退款。真实厂商 quote/root/revocation 和 enclave executor 尚未实现。模拟证明必须在 loopback+开发 faucet 下明确开启，Worker 也要单独 opt-in；演示无硬件保护。`tee` mode 仍拒绝。`scripts/demo_attestation.py` 仅演示校验，不等于 TEE。
- 隐私档位中各角色可见内容矩阵见 [`docs/user-guide.md`](docs/user-guide.md)。多数结果只证明摘要一致，不能证明语义正确或抵御串谋。
- 协调器对已固定 peer 的请求进行 Ed25519 签名互认；节点/客户端 API 请求使用 Ed25519 签名、时间戳和 nonce。TLS 仍必须用于公网传输。公钥引导 endpoint 只用于指纹核验。
- 每协调器单独维护 SQLite 点数账户及签名哈希链；ledger summary 交换不是全局共识。配置的 peer 可镜像任务并靠 outbox 最终重试；home 协调器长期/永久丢失、网络分区自动选主、拜占庭容错和自动余额迁移均不保证。
- 已领取任务的 Worker 心跳超过 30 秒过期时，Coordinator 尝试用同一已签名任务声明中预加密的 envelope 重派给未参与、设备/IP 组互异的本地在线 Worker；不增加 escrow。无可用替补时保留任务至原截止时间，再按超时规则退款。联邦旧 assignment 在原 Worker home Coordinator 的清理、Coordinator 故障和已完成 Worker 侧计算的补偿不构成跨协调器事务。
- 输入密文在任务完成、拒绝或超时后清理；结果密文在客户端 ACK 后逻辑删除。WAL、磁盘快照与 SSD 写放大意味着不保证物理擦除。
- 当前无模型执行沙箱、TEE、强反女巫凭证、密钥轮换和共识协议。协调器看到任务元数据；不要运行不可信模型代码或处理敏感数据。

## 本机单协调器演示

```bash
PYTHONPATH=src ./scripts/demo_three_nodes.sh
```

该演示启动一个协调器和三个本地节点，运行三方结算和重启余额验证。由于本机进程都来自同一 loopback IP，脚本显式使用 `--allow-shared-ip-demo` 绕过 IP 分组约束；这仅是本地流程演示，不代表独立网络节点或抗串谋验证。需要 Ollama 时先准备模型，再设置 `OLLAMA_MODEL=qwen2.5:3b`。普通模式使用标记为 placeholder 的结果，不伪装成真实模型推理。

## 版本、测试与开发

```bash
python -m ventilating_ai.client --version
PYTHONPATH=src python -m unittest discover -s tests -v
```

GitHub Actions 在 Python 3.10、3.11、3.12 上运行 unittest。版本记录见 `CHANGELOG.md`；联邦协议/威胁边界见 `docs/decentralized-ai-blueprint.md`。

v0.6.0 已发布，包含自报模型质量档位、签名模板插件、签名节点更新及本地隐私审计日志；运维边界与升级步骤见 [`docs/upgrade-0.6.0.md`](docs/upgrade-0.6.0.md)。模型与量化信息并非硬件证明，插件只支持声明式模板，不执行第三方代码。v0.7.0 已发布，补充协议版本协商、签名网络参数、举报与申诉记录，以及本地数据导出和注销能力，详见 [`docs/protocol-governance-abuse-privacy.md`](docs/protocol-governance-abuse-privacy.md)。v0.8.0 已发布，包含端到端冒烟流程、统一错误码和节点空闲资源控制；运行 `python scripts/smoke_e2e.py` 可验证本机安装到导出全流程。v0.9.0 已发布，准备受控测试网、默认关闭的匿名崩溃遥测、CLI 中英提示及低资源模式。最新发布为 v0.9.1，加入外部审计准备材料、哈希锁定依赖、SBOM/漏洞扫描与可复现发布流程；**目前还没有已开放的公共测试网，也没有已完成的外部审计、真实 TEE、共识或独立跨网络验证**。实验测试网的实际条件和 Worker 安装步骤见本页“v0.9.1 受控实验测试网”章节；值班/招募/清理手册见 [`docs/testnet-operations.md`](docs/testnet-operations.md)，遥测隐私说明见 [`docs/telemetry.md`](docs/telemetry.md)，v0.9 验收门槛与 1.0 最终清单见 [`docs/testnet-roadmap-0.9.md`](docs/testnet-roadmap-0.9.md) 及 [`docs/roadmap-to-1.0.md`](docs/roadmap-to-1.0.md)，资源策略和错误码见 [`docs/worker-resource-budgets.md`](docs/worker-resource-budgets.md) 与 [`docs/error-codes.md`](docs/error-codes.md)。项目现状和所需真实条件见 [`docs/project-status.md`](docs/project-status.md)。

用户入门见 [`docs/user-guide.md`](docs/user-guide.md)，公网种子协调器部署见 [`docs/coordinator-deployment.md`](docs/coordinator-deployment.md)，点数流转与模拟见 [`docs/point-economy.md`](docs/point-economy.md)，安全审查见 [`docs/security-review.md`](docs/security-review.md)。英语说明见 [`README.en.md`](README.en.md)。贡献及私密漏洞披露见 [`CONTRIBUTING.md`](CONTRIBUTING.md) 与 [`SECURITY.md`](SECURITY.md)。关键文件：`src/ventilating_ai/{coordinator,client,node,federation}.py`、`tests/`、`Dockerfile`、`docker-compose.yml`、`deploy/`、`scripts/start_federation.sh`。
