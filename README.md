# VentilatingAI — 阶段 0 + 本地 MVP

此仓库提供一个可运行的最小闭环：**节点注册与心跳 → 加密任务信封 → 本地模型推理 → 加密/签名回包 → 随机抽查 → 持久化点数结算 → 客户端验证并本地解密**。首期目标是个人自托管节点与文本问答，不支持支付/身份数据。

> 这是本机原型，不是生产服务。点数不可转让、不提现、不上链；输入数据按流程清理；隐私要求不受支持时拒绝任务，不静默降级。真实推理默认使用节点本机 Ollama；未配置/不可用时回退到标记清楚的占位结果。

## 安全边界（务必先读）

- RSA-OAEP 封装随机 AES-256-GCM 密钥，保护任务输入存储/传输；被分派的 Worker 在推理时必须解密，因此 **Worker 可以看到自己承接的明文**。协调器不会收到任务明文。此模式不等同于 TEE/MPC/HE 的“计算时保密”。
- 节点和客户端首次注册使用签名持钥证明；之后每个 API 请求均带 Ed25519 请求签名、时间戳与一次性 nonce。重放 nonce、伪造签名或已过期时间戳会被拒绝。节点结果与任务声明另有端到端签名。
- TLS 可选，默认仅监听本机 HTTP 方便演示。启用 TLS 后，节点/客户端用 `--ca-cert` 验证协调器证书。正式部署必须启用 TLS，并为节点公钥发现建立可信指纹/PKI；本地原型的首次注册不解决全局身份认证。
- `--privacy-mode confidential` 当前会在任务托管前返回错误；不会退化成 Worker 可见模式。首期显式支持的只有 `worker-visible`。
- Ollama 只由 Worker 访问其本机地址（默认 `http://127.0.0.1:11434`），不会由协调器调用。缺少模型配置或本机 Ollama 请求失败时，结果明确带有 `backend: placeholder`、`fallback: true` 与原因。Ollama 输出可能不确定，摘要抽查不等同于语义正确性证明。
- SQLite 文件保存点数账户、任务状态和签名账本事件，协调器重启后余额可恢复。协调器是单点，能拒绝服务或控制本地数据库；签名哈希链不等于多方共识。
- 输入密文在任务完成、拒绝或超时后从活动任务记录清理；结果密文在客户端验证并 ACK 后清理。由于 SQLite WAL、文件系统快照、SSD 写放大等因素，逻辑删除不是物理介质擦除。密钥在 `.vai/` 本地保存；无恢复机制，保护并备份（用户自行负责）这些目录。
- API 当前仍是小型原型：无细粒度速率限制、硬件隔离的模型沙箱、成熟密钥轮换、生产级审计运维或多方协调器一致性。不要处理敏感内容或暴露到公网。

## 安装

Python 3.10+：

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

## 三节点演示（含重启恢复）

```bash
./scripts/demo_three_nodes.sh
```

脚本会启动协调器和三个节点，发放开发专用的 10 点，设置抽查概率 100%，提交文本问答并结算 2 点。默认不设置 `OLLAMA_MODEL`，因此结果会标注占位 fallback。演示结束前脚本重启协调器并再次读取 Alice 与节点余额，验证 SQLite 持久化恢复。

若本机已安装 Ollama、且模型已拉取，可选择启用真实本地模型：

```bash
OLLAMA_MODEL=qwen2.5:3b ./scripts/demo_three_nodes.sh
```

脚本的节点日志和生成密钥/数据库放在 Git 忽略的 `.vai/demo/`。可用 `PORT=8899` 更换协调器端口。不要在保留重要数据的同一路径上运行该演示：它会清理 `.vai/demo/` 中的 demo SQLite 数据库以保证每次可重复。

## 手动运行

每个终端在仓库根目录执行：

```bash
export PYTHONPATH="$PWD/src"
```

### 1. 协调器

本机 HTTP 演示（仅 loopback）：

```bash
python -m ventilating_ai.coordinator \
  --host 127.0.0.1 --port 8787 \
  --db .vai/coordinator.sqlite3 --data-dir .vai/coordinator \
  --allow-dev-faucet --audit-probability 0.5 --task-timeout 300
```

开启 TLS 时提供已有证书和私钥：

```bash
python -m ventilating_ai.coordinator \
  --host 0.0.0.0 --port 8787 \
  --db .vai/coordinator.sqlite3 --data-dir .vai/coordinator \
  --tls-cert certs/server.crt --tls-key certs/server.key
```

生产部署证书必须匹配访问域名，客户端需信任相应 CA。不要把私钥放进 Git。

### 2. Worker 节点

没有 Ollama 时：

```bash
python -m ventilating_ai.node --coordinator http://127.0.0.1:8787 --worker-id node-1
```

有本地 Ollama 模型时：

```bash
python -m ventilating_ai.node --coordinator http://127.0.0.1:8787 \
  --worker-id node-1 --ollama-model qwen2.5:3b
```

HTTPS 协调器可使用 `--coordinator https://... --ca-cert certs/ca.crt`。其余节点用不同 `--worker-id` 启动。模型名可配置，模型必须已在该 Worker 本机安装。

### 3. 客户端

```bash
python -m ventilating_ai.client --coordinator http://127.0.0.1:8787 grant-demo --owner alice --amount 10
python -m ventilating_ai.client --coordinator http://127.0.0.1:8787 ask --owner alice --privacy-mode worker-visible --prompt "解释分布式系统中的单点故障。"
python -m ventilating_ai.client --coordinator http://127.0.0.1:8787 balance --owner alice
```

对不支持的计算隐私要求，明确请求 `--privacy-mode confidential` 会被拒绝，不会派发或扣点：

```bash
python -m ventilating_ai.client --coordinator http://127.0.0.1:8787 \
  ask --owner alice --privacy-mode confidential --prompt "不应运行的敏感问题"
```

HTTPS 时，在子命令前提供 `--ca-cert certs/ca.crt`。客户端/节点密钥路径默认为 `.vai/clients/<owner>/` 和 `.vai/nodes/<worker-id>/`。当前不支持身份密钥轮换；协调器会拒绝用新公钥覆盖已有身份。

`grant-demo` 仅在协调器以 `--allow-dev-faucet` 启动时有效。它是开发测试入口，不是正式点数发行机制。每个经验证的任务执行 Worker 获得 1 点，请求方为每个执行者支付 1 点；审计任务费用为 2 点。

## 文件清单

- `src/ventilating_ai/coordinator.py`：签名认证/nonce 防重放、可选 TLS、注册、任务调度、超时退款、持久化点数与签名账本。
- `src/ventilating_ai/node.py`：节点注册/心跳/签名请求、解密任务、运行模型适配层、加密并签名结果。
- `src/ventilating_ai/client.py`：客户端注册、请求签名、加密任务、签名验证、结果解密和 ACK 删除。
- `src/ventilating_ai/model_adapter.py`：Ollama 本地 `/api/generate` 适配器与显式占位回退。
- `src/ventilating_ai/crypto.py`、`http_client.py`：密钥、加密签名和带请求签名的 JSON HTTP 客户端。
- `scripts/demo_three_nodes.sh`：三节点演示及协调器重启后余额验证。
- `tests/`：加密单测、伪造请求签名拒绝、抽查不一致扣信誉、托管超时退款与持久化恢复。
- `docs/decentralized-ai-blueprint.md`：完整架构蓝图。

## 测试

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

此套件包含十项测试。演示脚本另做三节点端到端和协调器重启恢复检查。
