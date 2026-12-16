# VentilatingAI — 阶段 0 + 联邦 MVP

可运行闭环包括：**多协调器节点发现与注册同步 → 加密任务 → Ollama 本地推理 → 签名回包 → 跨协调器抽查/结算 → 持久化账本 → 客户端验证和解密**。

点数不可转让、不能提现、不上链。客户端必须显式选隐私档位；本系统不支持的隐私要求会失败关闭。这个仓库提供的 Docker Compose 示例启动两个协调器与两个 Worker，作为两容器/跨协调器演示。

## 普通用户三步上手

需要 Docker Compose v2 和 Python 3.10+。在仓库根目录：

1. 启动两协调器、两个节点：
   ```bash
   docker compose up --build -d
   ```
2. 安装主机侧客户端依赖：
   ```bash
   python3 -m venv .venv
   . .venv/bin/activate
   python -m pip install -r requirements.txt
   export PYTHONPATH="$PWD/src"
   ```
3. 创建演示额度并提交任务（P1 明文可见性需明确确认）：
   ```bash
   python -m ventilating_ai.client --coordinator http://127.0.0.1:8787 \
     --seeds-file deploy/host-seeds.txt grant-demo --owner alice --amount 10
   python -m ventilating_ai.client --coordinator http://127.0.0.1:8787 \
     --seeds-file deploy/host-seeds.txt ask --owner alice \
     --privacy-mode worker-visible --prompt "解释去中心化 AI。"
   ```

Compose 默认启用开发 faucet 和演示 federation token；不要把默认 token 用于真实网络。运行前可先设置随机长 token：

```bash
export VAI_FEDERATION_TOKEN="$(openssl rand -hex 32)"
docker compose up --build -d
```

容器不会自动安装 Ollama；没有配置本地模型时结果会明确标记占位 fallback。要跑两协调器演示脚本：`./scripts/demo_federation.sh`。脚本会创建任务、检查节点点数，容器留在后台；停止但保留点数卷用 `docker compose down`，**不要加 `-v`**，除非确认要清除持久化余额。

## 安全与信任边界

- **P1 `worker-visible`**：CLI 必须显式指定 `--privacy-mode worker-visible`。RSA-OAEP 封装 AES-256-GCM 密钥保护存储/传输；被选 Worker 执行时可以看到明文。它不是 TEE/MPC/HE 的计算时保密。
- **P2 `tee`**：`src/ventilating_ai/tee.py` 定义 TEE provider/attestation 接口桩，但当前没有硬件实现。`--privacy-mode tee` 和 `confidential` 都会在任务托管前拒绝，不会降级为普通 Worker 执行。
- **模型执行**：Ollama 仅由 Worker 访问 loopback `http://127.0.0.1:11434`；远程 Ollama URL 会被拒绝。设置节点 `--ollama-model` 或 Compose 的 `OLLAMA_MODEL`（见下文）启用本地模型；模型缺失/请求失败时回退占位结果并写明 `fallback=true` 与原因。
- **客户端/节点请求认证**：注册使用签名持钥证明；后续请求的 Ed25519 签名覆盖方法、路径、时间戳、nonce 和请求体摘要。健康检查、公钥引导和注册证明是协议引导例外。
- **联邦认证**：当前两协调器 MVP 使用配置到各 peer 的共享高熵 `VAI_FEDERATION_TOKEN` 做 HMAC 请求认证与 nonce 防重放。这是一个配置的信任域，不是免许可公钥网络；任一持有共享 token 的协调器可冒充另一个。真实跨机器部署必须启用 HTTPS/TLS、限制网络入口并安全分发 token。
- **节点公钥发现**：协调器周期性同步 Worker 公钥、归属协调器 URL 与签名账本摘要。TLS 可保护传输；仍需生产级 peer/节点身份 PKI 与密钥轮换。协调器列表/种子是用户配置的，不是中心目录。
- **账本/故障边界**：每个协调器持久化自己的 SQLite 账户及签名哈希链；peer 交换账本摘要，不进行全局共识。发起协调器负责托管与结算，任务在接受前会镜像给可用 peer；跨协调器结果和点数通过持久 outbox 重试。若发起协调器短暂宕机，远程节点仍可完成并由执行协调器保存结果，发起方恢复后补结算。镜像是冷备份，不是双节点拜占庭共识；永久丢失账户归属协调器不能保证安全地自动迁移余额。
- **数据清理**：输入密文在完成/拒绝/超时后从活动任务与 replica 快照清理；加密输出在客户端验证并 ACK 后清理。SQLite WAL、快照和 SSD 写放大意味着逻辑删除不保证物理擦除。
- 当前仍是原型：无执行沙箱、细粒度速率限制、强制 TLS、生产级密钥轮换与共识。默认只监听本机；不可用于敏感数据或公网生产。

## 跨协调器网络拓扑

- `deploy/coord-a-peers.txt`、`deploy/coord-b-peers.txt`：每个协调器的 peer URL 列表（一行一个 URL）。
- `deploy/seeds-a.txt`、`deploy/seeds-b.txt`：节点种子列表；第一条可用协调器作为节点“home”，节点随后会轮询所有种子领取任务。
- `deploy/host-seeds.txt`：宿主客户端访问的 URL 列表。
- 节点以签名证明注册到 home coordinator；协调器周期性同步注册节点与账本摘要。提交任务的协调器可将任务 envelope 发往远程 Worker 的 home coordinator。Worker 结果通过可重试 outbox 回传，源协调器验证节点签名后结算；跨协调器 Worker 的点数回到其 home coordinator。
- worker ID 应在联邦网络内唯一。真实跨机器使用可互相访问的 HTTPS 公网/内网 URL、有效证书和相同的安全 federation token；修改 peers/seeds 文本文件及 `--public-url`。切勿把 `localhost` 当作另一台机器的地址。

## 本地单协调器三节点演示

```bash
python3 -m venv .venv && . .venv/bin/activate
python -m pip install -r requirements.txt
./scripts/demo_three_nodes.sh
```

脚本启动单协调器和 3 个 Worker，强制 100% 抽查，客户端验证/解密结果，并重启协调器验证余额恢复。默认 fallback；如果本机已安装并拉取 Ollama 模型：

```bash
OLLAMA_MODEL=qwen2.5:3b ./scripts/demo_three_nodes.sh
```

它会重置 `.vai/demo/` 下的演示 SQLite 文件；该目录已加入 `.gitignore`。不要在包含重要数据的路径复用演示目录。

## 手动运行单协调器

协调器：

```bash
export PYTHONPATH="$PWD/src"
python -m ventilating_ai.coordinator --host 127.0.0.1 --port 8787 \
  --db .vai/coordinator.sqlite3 --data-dir .vai/coordinator \
  --allow-dev-faucet --audit-probability 0.5
```

Worker 必须配置种子文件或 `--coordinator`：

```bash
python -m ventilating_ai.node --worker-id node-1 \
  --seeds-file deploy/host-seeds.txt --data-dir .vai/nodes
```

如有 Ollama：`--ollama-model qwen2.5:3b`。Client 调用示例见“三步上手”。HTTPS 协调器使用 `--coordinator https://... --ca-cert certs/ca.crt`；协调器端通过成对的 `--tls-cert` 与 `--tls-key` 启用 TLS。

## API/实现概要

- 联邦同步：`POST /v1/federation/snapshot` 接收节点公钥和 ledger summary；`POST /v1/federation/replica` 保存签名任务副本。
- 跨协调器派发：`POST /v1/federation/dispatch` 让目标 home coordinator 本地 Worker 领取密文任务；`/result`、`/credit` 使用持久 outbox 重试。
- 节点和用户调用均使用 Ed25519 请求签名；客户端密文任务、节点加密结果分别签名，协调器验证后再结算。
- SQLite 表持久化节点、远端节点、任务副本、escrow、outbox、积分账户、账本摘要与事件；发起任务需至少一个 peer 确认副本（当 peer 已配置）。

主要文件：
- `src/ventilating_ai/coordinator.py`：HTTP API、认证、TLS、peer 同步、任务派发/镜像、超时退款、积分和账本。
- `src/ventilating_ai/federation.py`：seed 文本解析、联邦 HMAC 请求/防重放。
- `src/ventilating_ai/node.py`、`client.py`：多种子发现、请求签名、任务加密/验证。
- `src/ventilating_ai/model_adapter.py`、`tee.py`：Ollama 本地适配与 P2 fail-closed 桩。
- `Dockerfile`、`docker-compose.yml`、`deploy/`：双协调器/双节点部署拓扑。
- `scripts/demo_federation.sh`、`scripts/demo_three_nodes.sh`：容器联邦演示、本机单协调器演示。
- `docs/decentralized-ai-blueprint.md`：总体蓝图与本阶段联邦协议。

## 测试

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

套件包含 12 项测试，覆盖请求签名伪造拒绝、P2 不支持时失败关闭、审计不一致扣信誉/退款、超时退款、Ollama adapter、节点/密文加密，以及两个真实 HTTP coordinator 实例间的节点同步、账本摘要、跨协调器任务/积分结算和一方重启后的 outbox 恢复。`docker compose` 演示脚本需要 Docker Compose v2；当前环境没有 Docker，CI/本地单测通过独立 HTTP server 验证了联邦协议路径。
