# User-facing error codes

API errors now include `error_code` and `error`; CLI/API output uses the same stable identifiers. Use the code when searching logs or filing a bug. Messages can include request-specific detail, but the code is the support category. A code should not be interpreted as proof that a task was executed or charged; check task status and balances before retrying non-idempotent actions.

## HTTP/API codes

| Code | HTTP / meaning | What to do |
|---|---|---|
| `VAI-1400` | 400 — malformed request or invalid field | Check command spelling, required fields, size and accepted values; do not edit signed payloads after signing. |
| `VAI-1401` | 401 — missing/invalid signature, key, timestamp, pin, or identity | Confirm the correct local identity and coordinator fingerprint, clock synchronization, and that the identity is registered. Never trust a new coordinator key out-of-band. |
| `VAI-1402` | 402 — insufficient points | Check the owner balance and task's worker price/audit count; acquire points through valid completed work. Demo faucet use is loopback-only and development-only. |
| `VAI-1403` | 403 — authenticated identity lacks permission | Use the matching client or Worker identity and task owner; do not retry with another account's ID. |
| `VAI-1404` | 404 — task, Worker, report, or replica not found | Check the exact ID, coordinator that owns the task/report, and whether data was acknowledged or deleted. |
| `VAI-1409` | 409 — state conflict, duplicate, or eligibility/capacity conflict | Read task status; resolve duplicate IDs, worker capacity, independence, attestation, or appeal/report state before retrying. |
| `VAI-1410` | 410 — expired deadline or lease | Start a new task or use the documented recovery path; expired leases cannot be revived by retrying the same request. |
| `VAI-1413` | 413 — request too large | Reduce the payload or split the input. |
| `VAI-1422` | 422 — unsupported privacy mode or policy | Use a supported privacy mode. Confidential/TEE mode is unavailable unless the deployment has the required trusted hardware and verified runtime. |
| `VAI-1426` | 426 — API protocol missing or incompatible | Upgrade the Client, Worker, or Coordinator to a mutually supported protocol; inspect `/v1/protocol`. |
| `VAI-1429` | 429 — rate or capacity limit | Wait, reduce parallelism, or resolve capacity constraints; repeated rapid retries can extend throttling. |
| `VAI-1500` | 500 — unexpected Coordinator failure | Preserve the request ID/log timestamp, check Coordinator logs, and retry only after verifying task status and balance. |
| `VAI-1502` | 502 — upstream peer response invalid/unavailable | Check the named peer's health, pinned identity, protocol version, and logs. |
| `VAI-1503` | 503/504 or no reachable Coordinator | Check seed URL, DNS/network, TLS chain, firewall, Coordinator health, and peer availability. |

## Local CLI and Worker codes

| Code | Meaning | Resolution |
|---|---|---|
| `VAI-1100` | CLI arguments or configuration invalid | Re-run `--help`; supply paired flags together and use valid values. |
| `VAI-1200` | Local identity, state, or export operation failed | Check state-directory permissions, available disk space, archive destination, and backup status. Do not delete keys manually unless intentionally retiring that identity. |
| `VAI-5101` | Signed network governance rejected | Confirm the independently pinned authority public key, signature, parameter schema, effective time, and non-decreasing version. Do not remove the local governance version floor to bypass rollback protection. |
| `VAI-5102` | Seed pin/identity verification failed | Confirm the URL, coordinator ID, and fingerprint over an independent channel; reject unexplained key changes. |
| `VAI-5103` | Package installation/build failed | Check Python version, build tools, dependency availability, and package index access; retain the complete pip error. |
| `VAI-5201` | Worker idle RSS exceeded configured ceiling; Worker exits | Increase `--idle-memory-limit-mb` only after measuring host capacity; inspect Python/runtime memory and model subprocesses. The OS reclaims memory when the Worker exits. |
| `VAI-5202` | Informational automatic idle sleep | No action. Worker wakes after `--idle-sleep-seconds` and resumes polling/heartbeat. |
| `VAI-5300` | Per-task Worker/model processing failed; Worker continues | Inspect model adapter logs, local model availability, task privacy mode and input size; the process intentionally remains alive. |

## Compatibility and status behavior

Every `/v1/*` HTTP error uses a stable `VAI-####` code; malformed JSON and unexpected server failures also use the common error envelope. The health endpoint `/health` is a simple liveness response, not an API readiness or compatibility check. `GET /v1/protocol` reports protocol compatibility. Federation errors may additionally include peer-specific detail; do not expose private keys or report contents in support requests.

## Adding or changing an error

- Allocate a stable code from the matching range and update this table in the same change.
- Preserve the code when wording changes; do not reuse retired numbers for unrelated meanings.
- Include tests for both the API error envelope and the user-facing remedy where applicable.
- Avoid including prompts, decrypted task results, credentials, signatures, or private identity material in error messages/logs.

## 中文速查

| 编号 | 含义 | 建议处理 |
|---|---|---|
| `VAI-1100` | CLI 参数/配置错误 | 查看 `--help`，检查参数值和成对选项。 |
| `VAI-1200` | 本地身份、状态或导出失败 | 检查路径、权限、磁盘空间；删除前确认备份。 |
| `VAI-1400` | 请求字段无效 | 检查必填项、字段范围和签名内容。 |
| `VAI-1401` | 身份认证失败 | 检查密钥、时钟、注册身份和种子指纹。 |
| `VAI-1402` | 点数不足 | 查询余额、价格和所需 Worker 数；不要在生产使用演示赠点。 |
| `VAI-1403` | 身份无权执行操作 | 使用任务所属 Client 或对应 Worker 身份。 |
| `VAI-1404` | 资源不存在 | 核对 ID、归属 Coordinator 和数据是否已清理。 |
| `VAI-1409` | 状态/容量冲突 | 先查任务状态、Worker 独立性、容量和重复请求。 |
| `VAI-1410` | 任务/租约过期 | 新建任务或按恢复流程处理。 |
| `VAI-1413` | 请求太大 | 缩小输入或拆分任务。 |
| `VAI-1422` | 隐私模式/策略不支持 | 使用已支持模式；不要把软件模拟当作真实 TEE。 |
| `VAI-1426` | 协议不兼容 | 升级 Client、Worker 或 Coordinator 并检查 `/v1/protocol`。 |
| `VAI-1429` | 速率/容量限制 | 等待、降低并发或处理节点容量。 |
| `VAI-1500` | Coordinator 内部错误 | 查服务日志；重试前确认任务和余额。 |
| `VAI-1503` | Coordinator/网络不可达 | 检查 DNS、TLS、防火墙、种子服务和对等节点。 |
| `VAI-5101` | 签名治理配置被拒绝 | 核对权威公钥、签名、生效时间和版本；不要删回滚保护。 |
| `VAI-5102` | 种子身份/指纹校验失败 | 通过独立可信渠道核对 ID、URL 和指纹，切勿跳过校验。 |
| `VAI-5201` | Worker 空闲 RSS 超过上限并退出 | 检查进程内存和主机容量；模型服务内存需另行测量。 |
| `VAI-5202` | 自动休眠提示 | 无需操作；Worker 会醒来并恢复心跳和轮询。 |
| `VAI-5300` | 单次 Worker/模型执行失败 | 检查模型适配器和本地模型；Worker 会继续运行。 |

详尽原因、边界和恢复安全建议见上方英文表格。CLI 可用 `--lang zh` 或 `VAI_LANG=zh` 选择中文提示。
