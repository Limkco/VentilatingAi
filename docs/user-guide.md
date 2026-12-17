# VentilatingAI 用户指南

本指南面向运行客户端或贡献闲置算力的普通用户。VentilatingAI 0.3.0 是实验性 MVP：点数仅为本网络内部额度，不可转让、提现或兑换；请勿用于敏感信息或生产业务。

## 三步加入网络

### 1. 安装并取得协调器信息

安装 Python 3.10 或更高版本，并从可信管理员处取得协调器种子文件 `seeds.txt`。每行格式为：

```text
https://协调器域名:端口 coordinator-id sha256:64位公钥指纹
```

管理员应通过独立可信渠道交付并核对指纹。公钥指纹固定可校验协调器身份，但不能替代 TLS；公网请只使用 HTTPS 和有效证书。

在项目目录执行：

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
export PYTHONPATH="$PWD/src"
```

HTTPS 使用私有 CA 时，在下面命令中附加 `--ca-cert /path/to/ca.pem`。

### 2. 选择如何参与

**只使用网络**：准备好 seeds 文件后，客户端会在首次使用时创建本机身份密钥。不要删除或公开 `.vai/clients/`，也不要把密钥目录复制给不可信的人；密钥丢失没有恢复机制。

**贡献算力**：在能持续运行的电脑上另开终端启动 Worker。它只需要主动访问协调器，不需要公网 IP、入站端口或路由器端口转发：

```bash
export PYTHONPATH="/path/to/VentilatingAi/src"
python -m ventilating_ai.node --worker-id my-worker \
  --seeds-file /path/to/seeds.txt --data-dir "$HOME/.vai/nodes"
```

Worker 在推理时会看到任务明文。只在你愿意信任该任务数据及本机运行环境时接单。可以用 `Ctrl-C` 停止；请安全备份 `--data-dir` 中身份密钥，否则更换身份可能被协调器拒绝。

### 3. 提交任务、查余额

设置 `SEEDS` 为管理员提供的文件路径，然后提交一个**非敏感**文本问题：

```bash
SEEDS=/path/to/seeds.txt
python -m ventilating_ai.client --seeds-file "$SEEDS" ask \
  --owner alice --privacy-mode worker-visible \
  --prompt "用简单例子说明什么是联邦计算。"
```

较长文本可设置 `--chunk-size 2000`；默认上限为每片 4000 个字符。客户端会先切片并给每片保留不重叠的三个 Worker，只有当在线 Worker 数量至少为 `片段数 × 3` 才会发送；节点不足时会在传输前停止。可选 `--redact-sensitive` 在本机遮盖常见邮箱、电话和部分 API token，并在收到结果后本机还原占位符。它不是通用敏感信息识别器，请检查覆盖结果。每片结果会分别返回在 `chunks` 数组中，不做跨片语义合并。

CLI 会在本机加密输入，签名任务，验证 Worker 签名并在本机解密结果；完成后会尝试自动读取余额和信誉。也可以单独查看账户或任务状态：

```bash
python -m ventilating_ai.client --seeds-file "$SEEDS" balance --owner alice
python -m ventilating_ai.client --seeds-file "$SEEDS" workers
python -m ventilating_ai.client --seeds-file "$SEEDS" status TASK_ID --owner alice
```

## 如何赚取和花费点数

- Worker 完成有效任务、结果通过当前验证流程后获得 1 点，并可能增加信誉。Worker 可以查看自己的奖励：
  `python -m ventilating_ai.client --seeds-file "$SEEDS" worker-balance --owner alice --worker-id my-worker`
- 默认高可信策略每个任务要求 **3 个不同的在线 Worker**，任务创建时托管 3 点（每个参与副本最高 1 点）。三者结果摘要至少 2/3 一致即按多数结果返回；一致者按个数各获得 1 点，不一致者不获点并下调信誉，少于 3 点奖励的差额退还请求者。若没有多数，任务拒绝并全额退款。
- 因此默认成功任务净成本通常为 2 点（2/3 一致），三者一致时最高为 3 点；无需按模型 token 计费。实际 escrow、退款和分配在任务状态/CLI 中显示。每个长文本片段分别创建一个任务，默认需每片 3 个互不重复的 Worker，所以完整请求的 escrow 上限为 `3 × 片段数` 点。
- 客户端会在发送任何片段前预留不重叠 Worker 组，避免同一次请求中的单个节点看到多个片段。若在线 Worker 少于 `3 × 片段数`，客户端在发送任务前停止；若节点之后不可用/容量不足，任务可能失败或超时并退款。
- 多数一致只表示签名结果摘要相同，不证明答案真实正确；同一模型、软件或运营方可能串谋/产生同样错误结果。降低 Coordinator 的 `--audit-probability` 会显式放弃默认三方多数策略，生产不建议降低。
- 点数是协调器记账的内部额度，没有现金价值、不可转账，当前各协调器账本也不是全网共识账本。
- **演示 faucet 仅用于本机开发**，可在确认协调器为隔离开发实例且显式启用时运行 `grant-demo`。它会凭空造点；绝不能在公网或生产环境启用。生产默认关闭，Compose 默认关闭；教程启动脚本为了演示会主动打开，不能当作生产部署脚本。

## 隐私档位：各方能看到什么

| 档位/模式 | 请求者（客户端） | 执行 Worker | Coordinator / Federation peer | 当前能力与边界 |
|---|---|---|---|---|
| P0 本地执行 | 完整输入与输出 | 无远端 Worker | 无任务提交 | 不是当前 CLI 的推理路径；可在自有设备本地运行模型。 |
| P1 `worker-visible`，默认三方多数 | 完整原文、所有分片和结果；可选择本地掩码并在本地还原 | 每个 Worker 只收到分配给它的单个片段；同一请求中客户端不重用 Worker。该片段执行时对该 Worker 可见；每片通常有 3 个独立副本 | 输入信封是密文，但可见任务/用户/Worker/时序/片段数量等元数据；不能解密任务内容 | 可用。依赖用户端切片和三 Worker 多数结果摘要；不是计算时保密。开启敏感字段掩码后，仅识别常见邮箱、电话和部分 API token，不能保证捕获任意敏感信息。 |
| P2 TEE 执行 | 完整输入与输出 | 若将来真实硬件/软件栈落地，设计目标是仅 TEE enclave 获得明文 | 元数据可见；不应获得任务明文 | **尚未提供 TEE 执行。** 新增的证明验证器可检查证书链、挑战 nonce、时效和 measurement 白名单，但未接入任务准入，也未绑定真实厂商根证书。 |
| 模拟 Attestation | 测试输入/结果 | 测试软件密钥签名的模拟证明，不代表 enclave | 测试环境可见测试数据 | 仅验证代码路径；证明必须显式标记 `simulated`，验证器生产默认拒绝。它不构成 P2，也不提供隐私。 |

公网 TLS 仍必需。即使应用层逻辑删除，WAL、备份、快照或 SSD 写放大也意味着不能承诺物理擦除。默认多数仅对密文结果 digest 做比对，不能抵御 Worker 串谋、同模型共因错误或证明答案正确。

## 常见问题

**提交提示点数不足（HTTP 402）怎么办？** 运行 Worker 并完成任务赚取点数，或稍后再试。`grant-demo` 只适用于隔离开发演示，不能用于生产。

**没有可用 Worker / 容量已满（HTTP 409 或 429）怎么办？** 用 `workers` 检查在线节点；Worker 心跳过期、并发容量或每小时额度都可能导致暂时无法接单。减少并发或稍后重试。

**为什么 `tee` / `confidential` 失败？** 这两个档位尚未实现。任务不会静默降级，也不会在托管前扣点。

**协调器指纹或签名验证失败怎么办？** 不要跳过或忽略。检查管理员提供的 URL、ID 和 SHA-256 指纹是否通过独立可信渠道核对，并确认系统时间正确。

**客户端/Worker 换机器后无法注册怎么办？** 身份绑定到本地密钥，当前不支持自助密钥轮换或找回。迁移时需安全迁移完整身份与设备密钥；不要通过创建多个身份尝试绕过限制。丢失密钥后暂时没有恢复流程。

**Worker 任务失败或结果超时怎么办？** 用 `status TASK_ID --owner alice` 查看状态。协调器会在任务截止后清理输入信封并退还未结算 escrow；节点失败后可能要等租约/任务超时再恢复。

**Docker Compose 演示是否已验证？** 仓库现有环境中 Docker 不可用，Compose/跨机器容器演示尚未实际运行。请勿把 YAML 解析或本机进程演示当作生产部署验证。

更多技术边界见 [`decentralized-ai-blueprint.md`](decentralized-ai-blueprint.md) 和 [`security-review.md`](security-review.md)。
