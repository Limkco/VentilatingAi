"""Small built-in English/Chinese catalog for operational CLI prompts."""
from __future__ import annotations

import os

SUPPORTED_LANGUAGES=("en","zh")
MESSAGES={
    "invalid_request":{"en":"Invalid request. Check required fields, values, and task state.","zh":"请求无效：检查必填字段、取值和任务状态。"},
    "permission_denied":{"en":"This identity is not allowed to perform the action. Use the matching account or Worker ID.","zh":"当前身份无权执行此操作：请使用匹配的账户或 Worker ID。"},
    "not_found":{"en":"The requested task, Worker, report, or replica was not found. Verify its ID and owning Coordinator.","zh":"未找到指定任务、Worker、举报或副本：核对 ID 及归属 Coordinator。"},
    "expired":{"en":"The task or lease expired. Start a new task or use the documented recovery path.","zh":"任务或租约已过期：新建任务或使用文档中的恢复流程。"},
    "payload_large":{"en":"The request is too large. Reduce or split the input.","zh":"请求过大：缩小输入或拆分任务。"},
    "server_error":{"en":"The Coordinator encountered an unexpected error. Check its logs and task status before retrying.","zh":"Coordinator 遇到意外错误：重试前检查日志和任务状态。"},
    "points_insufficient":{
        "en":"Insufficient points. Check the account balance and current worker price; demo grants are loopback-only.",
        "zh":"点数不足：检查账户余额和当前节点价格；演示赠点仅限本机回环模式。"},
    "rate_limited":{
        "en":"Request rate or Worker capacity limit reached. Wait, reduce concurrency, or resolve the capacity issue.",
        "zh":"请求触发速率或节点容量限制：稍后重试、降低并发或先处理容量问题。"},
    "privacy_unsupported":{
        "en":"The selected privacy mode is unsupported; the task was not accepted or charged. TEE is not generally available.",
        "zh":"当前隐私模式不受支持；任务未接收、未扣点。TEE 目前并非通用可用。"},
    "protocol_upgrade":{
        "en":"Protocol versions are incompatible. Upgrade the Client, Worker, or Coordinator and verify supported API versions.",
        "zh":"协议版本不兼容：升级客户端、Worker 或 Coordinator，并确认 API 版本兼容。"},
    "auth_failed":{
        "en":"Authentication failed. Check the local identity, coordinator pin, and system clock.",
        "zh":"身份验证失败：检查本地身份、协调器指纹和系统时间。"},
    "pin_failed":{
        "en":"Coordinator identity pin mismatch. Verify URL, coordinator ID, and fingerprint through an independent trusted channel.",
        "zh":"协调器身份指纹不匹配：通过独立可信渠道核对 URL、协调器 ID 和指纹。"},
    "no_eligible_workers":{
        "en":"No eligible independent Workers are online. Check availability, model tier, attestation, network groups, and capacity.",
        "zh":"没有符合条件的独立 Worker 在线：检查可用性、模型档位、attestation、网络组和容量。"},
    "request_conflict":{
        "en":"The request conflicts with current identity or task state. Check the IDs and task status before retrying.",
        "zh":"请求与当前身份或任务状态冲突：检查 ID 和任务状态后再重试。"},
    "peer_error":{"en":"Federation peer verification or response failed. Check the pinned peer identity, protocol, and service logs.","zh":"联邦对等节点验证或响应失败：检查固定身份、协议版本和服务日志。"},
    "coordinator_unreachable":{
        "en":"Coordinator unavailable. Check seed URLs, DNS, network, TLS, firewall, and service health.",
        "zh":"协调器暂时不可达：检查种子 URL、DNS、网络、TLS、防火墙和服务状态。"},
    "governance_rejected":{
        "en":"Signed network governance was rejected. Verify the authority key, signature, effective time, and monotonic version.",
        "zh":"签名网络治理配置被拒绝：检查权威公钥、签名、生效时间和递增版本。"},
    "state_error":{
        "en":"Local state or configuration error. Check file permissions, disk space, and the configured paths.",
        "zh":"本地状态或配置错误：检查文件权限、磁盘空间和配置路径。"},
    "coordinator_faucet_on":{"en":"WARNING: development faucet enabled; synthetic points can be minted. Never expose this Coordinator publicly.","zh":"警告：开发赠点已启用，可生成模拟点数。切勿将此 Coordinator 暴露到公网。"},
    "coordinator_faucet_off":{"en":"Development faucet disabled (production-safe default).","zh":"开发赠点已关闭（生产安全默认值）。"},
    "coordinator_listening":{"en":"Coordinator listening at {url}; request signatures required except health/bootstrap.","zh":"Coordinator 正在 {url} 监听；除健康检查/引导端点外均要求请求签名。"},
    "worker_task_failed":{"en":"Worker task/model execution failed; the Worker will continue.","zh":"Worker 任务或模型执行失败；节点进程将继续运行。"},
    "seed_pin_warning":{"en":"Seed is unavailable or its identity pin failed; trying the next configured seed.","zh":"种子协调器不可用或身份指纹校验失败；尝试下一个已配置种子。"},
    "worker_registered":{
        "en":"Worker registered with its home Coordinator.",
        "zh":"Worker 已向归属 Coordinator 注册。"},
    "worker_stopping":{
        "en":"Worker stopping.",
        "zh":"Worker 正在停止。"},
    "idle_sleep":{
        "en":"Worker idle; entering automatic sleep and will wake to resume heartbeats and polling.",
        "zh":"Worker 空闲；即将自动休眠，醒来后会继续发送心跳并轮询任务。"},
    "idle_memory_exceeded":{
        "en":"Worker idle RSS exceeded its configured limit; exiting so the operating system can reclaim memory.",
        "zh":"Worker 空闲 RSS 超出配置上限；进程将退出以便操作系统回收内存。"},
    "telemetry_disabled":{
        "en":"Anonymous crash telemetry is disabled. No reports are sent.",
        "zh":"匿名崩溃遥测已关闭，不会发送报告。"},
    "telemetry_enabled":{
        "en":"Anonymous crash telemetry is enabled for the configured HTTPS endpoint.",
        "zh":"已为配置的 HTTPS 端点开启匿名崩溃遥测。"},
    "telemetry_disabled_now":{
        "en":"Anonymous crash telemetry has been disabled.",
        "zh":"匿名崩溃遥测已关闭。"},
    "telemetry_saved":{
        "en":"Telemetry preference saved.",
        "zh":"遥测偏好设置已保存。"},
    "task_progress":{"en":"Task {current}/{total}: {task_id}","zh":"任务 {current}/{total}：{task_id}"},
    "task_assigned":{"en":"Assigned: {workers}; audit={audit}; escrow={fee} point(s)","zh":"已分配节点：{workers}；审计={audit}；托管={fee} 点"},
    "chunking":{"en":"Client-side chunking: {count} pieces; each piece uses a disjoint Worker group.","zh":"客户端分块：共 {count} 块；每块分配给不同 Worker 组。"},
    "redaction":{"en":"Client-side redaction masked {count} distinct value(s); review which sensitive patterns were detected.","zh":"客户端脱敏：已遮蔽 {count} 个不同值；请检查是否识别出目标敏感信息。"},
    "recovered_replica":{"en":"Recovered from a replica; escrow/reputation settlement is pending manual origin reconciliation.","zh":"已从副本恢复结果；托管和信誉结算仍待归属协调器人工核对。"},
    "chunk_merge":{"en":"Chunk merge: {method} (on this Client only).","zh":"分块合并：{method}（仅在此 Client 本地执行）。"},
    "merge_fallback":{"en":"Local merge model unavailable; used deterministic ordered rules.","zh":"本地合并模型不可用；已使用确定性的顺序规则。"},
    "result_label":{"en":"Result:","zh":"结果："},
    "signature_verified":{"en":"Signature verified; each chunk result was decrypted locally.","zh":"签名已验证；各分块结果均在本地解密。"},
    "balance_label":{"en":"Balance: {balance} point(s)","zh":"余额：{balance} 点"},
    "reputation_label":{"en":"Reputation: {values}","zh":"信誉：{values}"},
    "balance_unavailable":{"en":"Balance/reputation temporarily unavailable; run balance or workers to retry.","zh":"余额或信誉暂时不可用；运行 balance 或 workers 重试。"},
    "low_memory_client":{"en":"Low-memory mode enabled: prompt chunks are capped at 1200 characters and local synthesis is disabled.","zh":"低内存模式已启用：提示分块限制为 1200 字符，并关闭本地合并推理。"},
    "low_memory_worker":{"en":"Low-memory mode enabled: tighter polling, 192 MiB idle RSS ceiling, and dashboard disabled.","zh":"低内存模式已启用：降低轮询频率、空闲 RSS 上限设为 192 MiB，并关闭仪表盘。"},
    "rss_status":{"en":"Idle RSS {rss:.1f} MiB; configured ceiling {limit:.1f} MiB.","zh":"空闲 RSS {rss:.1f} MiB；配置上限 {limit:.1f} MiB。"},
    "export_done":{
        "en":"Local data archive created and selected local identity/state removed.",
        "zh":"本地数据归档已创建，所选本地身份和状态已删除。"},
}


def normalize_language(value):
    value=(value or "").strip().lower().replace("_","-")
    if value.startswith("zh"):
        return "zh"
    if value.startswith("en"):
        return "en"
    return "en"


def default_language():
    return normalize_language(os.environ.get("VAI_LANG","en"))


def translate(key,language=None,**values):
    lang=normalize_language(language or default_language())
    text=MESSAGES.get(key,{}).get(lang) or MESSAGES.get(key,{}).get("en") or key
    return text.format(**values)


def configure_plain_text(enabled):
    if enabled:
        os.environ["NO_COLOR"]="1"
        os.environ["TERM"]="dumb"
    return bool(enabled)
