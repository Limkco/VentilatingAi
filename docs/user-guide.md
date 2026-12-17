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

CLI 会在本机加密输入，签名任务，验证 Worker 签名并在本机解密结果；完成后会尝试自动读取余额和信誉。也可以单独查看账户或任务状态：

```bash
python -m ventilating_ai.client --seeds-file "$SEEDS" balance --owner alice
python -m ventilating_ai.client --seeds-file "$SEEDS" workers
python -m ventilating_ai.client --seeds-file "$SEEDS" status TASK_ID --owner alice
```

## 如何赚取和花费点数

- Worker 完成有效任务、结果通过当前验证流程后获得 1 点，并可能增加信誉。Worker 可以查看自己的奖励：
  `python -m ventilating_ai.client --seeds-file "$SEEDS" worker-balance --owner alice --worker-id my-worker`
- 提交任务时会从请求者余额托管点数。默认抽查可能分配两个 Worker，因此一次任务可能扣 1 或 2 点；实际 escrow 数会在提交时显示。
- 成功结算后，Worker 获得对应奖励；任务到期会退款；抽查结果摘要不一致时任务被拒绝并退款，同时调整信誉。
- 点数是协调器记账的内部额度，没有现金价值、不可转账，当前各协调器账本也不是全网共识账本。
- **演示 faucet 仅用于本机开发**，可在确认协调器为隔离开发实例且显式启用时运行 `grant-demo`。它会凭空造点；绝不能在公网或生产环境启用。生产默认关闭，Compose 默认关闭；教程启动脚本为了演示会主动打开，不能当作生产部署脚本。

## 隐私档位怎么选

| 选项 | 当前状态 | 适用建议 |
|---|---|---|
| `worker-visible` | 当前可用。内容在传输和存储中加密，但指定 Worker 执行期间能读到明文。 | 仅用于你愿意让执行节点看到的非敏感内容。 |
| `tee` | 暂不支持，服务会失败关闭。 | 不是当前产品能力，不会自动降级。 |
| `confidential` | 暂不支持，服务会失败关闭。 | 不是当前产品能力，不会自动降级。 |

当前没有 TEE 远程证明、执行沙箱或计算时保密。协调器会看到任务元数据；TLS 是公网必需条件。即使删除任务，WAL、备份、快照或 SSD 写放大也意味着不能承诺物理擦除。

## 常见问题

**提交提示点数不足（HTTP 402）怎么办？** 运行 Worker 并完成任务赚取点数，或稍后再试。`grant-demo` 只适用于隔离开发演示，不能用于生产。

**没有可用 Worker / 容量已满（HTTP 409 或 429）怎么办？** 用 `workers` 检查在线节点；Worker 心跳过期、并发容量或每小时额度都可能导致暂时无法接单。减少并发或稍后重试。

**为什么 `tee` / `confidential` 失败？** 这两个档位尚未实现。任务不会静默降级，也不会在托管前扣点。

**协调器指纹或签名验证失败怎么办？** 不要跳过或忽略。检查管理员提供的 URL、ID 和 SHA-256 指纹是否通过独立可信渠道核对，并确认系统时间正确。

**客户端/Worker 换机器后无法注册怎么办？** 身份绑定到本地密钥，当前不支持自助密钥轮换或找回。迁移时需安全迁移完整身份与设备密钥；不要通过创建多个身份尝试绕过限制。丢失密钥后暂时没有恢复流程。

**Worker 任务失败或结果超时怎么办？** 用 `status TASK_ID --owner alice` 查看状态。协调器会在任务截止后清理输入信封并退还未结算 escrow；节点失败后可能要等租约/任务超时再恢复。

**Docker Compose 演示是否已验证？** 仓库现有环境中 Docker 不可用，Compose/跨机器容器演示尚未实际运行。请勿把 YAML 解析或本机进程演示当作生产部署验证。

更多技术边界见 [`decentralized-ai-blueprint.md`](decentralized-ai-blueprint.md) 和 [`security-review.md`](security-review.md)。
