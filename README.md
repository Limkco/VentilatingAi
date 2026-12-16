# VentilatingAI — 去中心化 AI 本地 MVP

本仓库包含阶段 0（协议/威胁边界原型）和一个可运行的最小闭环：**节点注册与心跳 → 加密任务信封 → 占位文本推理 → 签名回包 → 抽查重算 → 点数结算 → 客户端本地解密**。

> 当前实现用于本机演示与架构验证，**不是生产服务**。它没有 TLS、客户端认证、强身份系统、TEE、沙箱模型运行时或可抵抗协调器管理员篡改的账本共识。请只使用虚构的非敏感文本，并只监听本机。

## 本次默认决策

- 目标用户：个人自托管节点；首个工作负载：文本问答。
- 首期只支持文本，不处理支付或身份数据。
- P1 原型：客户端持密钥，使用 RSA-OAEP 公钥封装 + AES-256-GCM 加密任务，Ed25519 签署任务与节点回包。TEE 是后续可选增强，不在本 MVP 中实现。
- 点数不可转让、不能提现，只用于内部服务额度；成功贡献的节点获得点数，任务请求方支付点数。
- 验证：协调器按配置随机抽查；抽查任务由第二个独立节点重算并比较结果摘要。信誉分只作轻量路由信号。
- 首期单协调器，账本为协调器签名的哈希链事件日志；不上链。
- 数据默认不保留：执行输入密文在任务完成/拒绝时从活动任务记录删除；加密结果由客户端取回并确认后删除。密钥由用户本地持有，不提供恢复。

## 安全边界（务必先读）

此 P1 是**加密传输与接收方密钥封装原型**，不是通用的“计算时密文仍不可见”。被分配的 Worker 必须在执行时解密输入，因此 Worker 可以看到自己承接的任务明文；协调器只看到密文、路由元数据、资源/结算状态和结果摘要。RSA/AES 混合加密保护存储/传输，不能抵御恶意 Worker、已攻陷节点、侧信道或全局流量分析。

本版本还存在这些刻意保留的原型限制：

- HTTP 明文、无用户/节点请求认证。节点回包有 Ed25519 签名，客户端任务提交也有签名，但协调器没有完整的认证/授权会话机制。客户端通过协调器发现节点公钥，尚无独立指纹/证书认证，因此恶意协调器或中间人可替换公钥并实施中间人攻击；只可在本机可信环境演示。
- 单协调器可拒绝服务、查看元数据、修改其本地数据库；哈希链事件可检测部分篡改，但协调器持有签名密钥，不能等同于多方共识或不可抵赖的外部见证。
- 占位推理是确定性字符串回显式实现，不连接真实模型；替换模型前必须增加资源隔离、网络策略、依赖供应链控制和适配任务验证器。
- 审计按输出摘要比较，只适用于确定性占位任务。它不证明回答语义正确；真实非确定性 LLM 需要任务特定验证策略。
- 信誉分是演示级指标，暂不用于惩罚性封禁；账户点数与账本也不是金融服务。
- Python 进程终止、磁盘快照和 SSD 写放大意味着应用层删除不保证物理介质擦除。完成后会清除活动数据库记录中的输入/输出密文引用，但 SQLite/WAL、备份或底层存储仍可能保留历史块；生产版需设计 WAL checkpoint、加密卷与密钥销毁策略。
- 客户端私钥保存在本机 `.vai/clients/<owner>/`，节点密钥保存在 `.vai/nodes/<worker-id>/`，协调器密钥/数据库在 `.vai/`。保护这些目录，不要提交或分享。

## 环境准备

要求 Python 3.10+。安装密码学依赖：

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

无需安装项目包；以下命令设置 `PYTHONPATH=src`。运行演示脚本即可自动设置。

## 一键三节点演示

```bash
./scripts/demo_three_nodes.sh
```

脚本会启动一个本机协调器和三个独立 Worker，等待节点注册，发放**仅供演示**的 10 点，提交一条文本任务。在演示中抽查概率固定为 100%，因此需由两个不同节点计算并比对，任务费用为 2 点。脚本展示加密结果经签名验证后在客户端解密，并打印 Alice 和节点余额。脚本退出时会停止进程；SQLite 数据、节点/客户端私钥和日志保留在被 Git 忽略的 `.vai/demo/`，便于检查。

可以自定义端口：

```bash
PORT=8899 ./scripts/demo_three_nodes.sh
```

如需清理演示状态，在确认不再需要密钥/日志后手动删除 `.vai/demo/`。

## 手动运行

在仓库根目录打开多个终端。每个终端先执行：

```bash
export PYTHONPATH="$PWD/src"
```

终端 1：启动协调器（开发额度发放器仅用于本地演示）：

```bash
python -m ventilating_ai.coordinator \
  --host 127.0.0.1 --port 8787 \
  --db .vai/coordinator.sqlite3 --data-dir .vai/coordinator \
  --allow-dev-faucet --audit-probability 0.5
```

终端 2–4：启动三个节点：

```bash
python -m ventilating_ai.node --coordinator http://127.0.0.1:8787 --worker-id node-1
python -m ventilating_ai.node --coordinator http://127.0.0.1:8787 --worker-id node-2
python -m ventilating_ai.node --coordinator http://127.0.0.1:8787 --worker-id node-3
```

终端 5：创建本地测试额度、提交问答：

```bash
export PYTHONPATH="$PWD/src"
python -m ventilating_ai.client --coordinator http://127.0.0.1:8787 grant-demo --owner alice --amount 10
python -m ventilating_ai.client --coordinator http://127.0.0.1:8787 ask --owner alice --prompt "解释分布式系统中的单点故障。"
python -m ventilating_ai.client --coordinator http://127.0.0.1:8787 balance --owner alice
python -m ventilating_ai.client --coordinator http://127.0.0.1:8787 balance --owner node-1
```

协调器默认不启用开发额度发放器；关闭 `--allow-dev-faucet` 时，`grant-demo` 会被拒绝。实际网络中，用户应通过有效贡献获得点数或由协议定义的可信初始额度机制，而不是开放 faucet。

## 模块清单

- `src/ventilating_ai/coordinator.py`：HTTP API、Worker 注册/心跳、任务派发、SQLite 状态机、点数托管/结算、信誉更新、审计重算比对、签名哈希链账本。
- `src/ventilating_ai/node.py`：节点密钥生成/持久化、注册/心跳、拉取任务、解密输入、占位执行、加密给客户端、签名结果。
- `src/ventilating_ai/client.py`：开发额度/余额命令、获取 Worker 公钥、按候选节点创建加密信封、签署任务、等待结果、验证节点签名/摘要并本地解密。
- `src/ventilating_ai/crypto.py`：RSA-OAEP、AES-GCM、Ed25519、规范化 JSON、密钥文件操作。
- `src/ventilating_ai/http_client.py`：标准库 JSON HTTP 客户端。
- `scripts/demo_three_nodes.sh`：协调器 + 三节点本机演示。
- `docs/decentralized-ai-blueprint.md`：完整蓝图设计文档。

## 状态与 API 摘要

- `POST /v1/workers/register`、`POST /v1/workers/heartbeat`、`GET /v1/workers`
- `POST /v1/tasks`：签名任务信封与按节点封装的密钥；协调器托管点数并选主节点/可选审计节点。
- `POST /v1/workers/claim`：Worker 拉取自己的加密任务；租约到期后允许重试。
- `POST /v1/tasks/{task_id}/result`：Worker 提交加密结果、摘要与 Ed25519 签名。
- `GET /v1/tasks/{task_id}?owner=...`：查询任务；`POST /v1/tasks/{task_id}/ack`：客户端确认取回并触发结果删除。
- `GET /v1/accounts/{account_id}/balance`、`GET /v1/ledger`、`GET /v1/ledger/public-key`
- `POST /v1/dev/grant`：仅当启动参数 `--allow-dev-faucet` 开启时可用。

任务状态为 `pending → running → complete`，摘要抽查不一致则进入 `rejected` 并退回托管点数。每个完成任务的 Worker 获得 1 点，用户为每个执行者支付 1 点。任务结算使用数据库事务，任务 ID 与每节点任务关系有唯一约束，避免最简单的重复结算问题。

## 测试

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

测试覆盖任务密钥封装的任务/接收方绑定、加密结果往返和 Ed25519 签名验证。完整三节点端到端验证使用上面的演示脚本。

## 设计文档

详见 [`docs/decentralized-ai-blueprint.md`](docs/decentralized-ai-blueprint.md)。本次实现将用户确认的八项默认值具体化为本机演示配置；高隐私计算、生产级认证、节点沙箱、多方账本和真实模型执行仍属后续工作。
