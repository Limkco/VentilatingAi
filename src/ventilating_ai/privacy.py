"""Client-side prompt chunking and reversible, opt-in sensitive text masking."""
from __future__ import annotations

import re
from collections import OrderedDict

# Heuristic detectors for common direct identifiers and secrets. These are not a
# general-purpose DLP engine; users must inspect masked text themselves.
_PATTERNS = re.compile(
    r"(?P<private_key>-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----)"
    r"|(?P<email>[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,})"
    r"|(?P<api_key>\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16})\b)"
    r"|(?P<secret_field>\b(?:api[_-]?key|secret|token|password)\s*[:=]\s*['\"]?[A-Za-z0-9._~+/=-]{8,})"
    r"|(?P<jwt>\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b)"
    r"|(?P<identity>(?<!\d)[1-9]\d{5}(?:18|19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[0-9Xx](?!\d))"
    r"|(?P<bank_card>(?<!\d)(?:\d[ -]?){12,18}\d(?!\d))"
    r"|(?P<phone>(?<!\w)\+?\d[\d(). -]{7,}\d(?!\w))"
    r"|(?P<address>(?:(?:北京市|上海市|天津市|重庆市|香港特别行政区|澳门特别行政区|[\u4e00-\u9fff]{2,}(?:省|自治区|市|县))[\u4e00-\u9fffA-Za-z0-9-]{2,36}(?:路|街|道|巷|弄|号|栋|单元|室)\w{0,8})|(?:\d{1,6}\s+[A-Za-z0-9.-]+(?:\s+[A-Za-z0-9.-]+){0,5}\s+(?:Street|St|Road|Rd|Avenue|Ave|Lane|Ln|Drive|Dr|Boulevard|Blvd)\b))",
    re.IGNORECASE,
)


def _luhn_valid(value: str) -> bool:
    digits=[int(char) for char in value if char.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    total=0
    parity=len(digits)%2
    for index,digit in enumerate(digits):
        if index%2==parity:
            digit*=2
            if digit>9: digit-=9
        total+=digit
    return total%10==0



def redact_sensitive(text: str) -> tuple[str, dict[str, str]]:
    """Replace common emails, phone numbers and key tokens with local placeholders.

    The returned mapping contains the original values and must remain client-side.
    Masking only protects exact matches; it does not identify names or arbitrary secrets.
    """
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    mapping: OrderedDict[str, str] = OrderedDict()

    def replace(match: re.Match[str]) -> str:
        value = match.group(0)
        if match.lastgroup=="bank_card" and not _luhn_valid(value):
            return value
        placeholder = next((key for key, original in mapping.items() if original == value), None)
        if placeholder is None:
            placeholder = f"[[VAI_PRIVATE_{len(mapping) + 1}]]"
            mapping[placeholder] = value
        return placeholder

    return _PATTERNS.sub(replace, text), dict(mapping)


def restore_sensitive(text: str, mapping: dict[str, str]) -> str:
    """Restore only known placeholders in a client-received string."""
    if not isinstance(text, str) or not isinstance(mapping, dict):
        raise TypeError("text and mapping must be strings and a mapping")
    restored = text
    # Longer placeholders first, should future token formats allow nesting.
    for placeholder in sorted(mapping, key=len, reverse=True):
        if not isinstance(placeholder, str) or not isinstance(mapping[placeholder], str):
            raise ValueError("placeholder mappings must contain strings")
        restored = restored.replace(placeholder, mapping[placeholder])
    return restored


def partition_worker_groups(workers: list[dict], group_count: int, replicas: int = 3) -> list[list[dict]]:
    """Reserve disjoint, device/IP-independent groups before any task is sent."""
    if not isinstance(group_count, int) or isinstance(group_count, bool) or group_count < 1:
        raise ValueError("group_count must be a positive integer")
    if not isinstance(replicas, int) or isinstance(replicas, bool) or replicas < 1:
        raise ValueError("replicas must be a positive integer")
    unique = []
    seen = set()
    for worker in workers:
        worker_id = worker.get("worker_id") if isinstance(worker, dict) else None
        if isinstance(worker_id, str) and worker_id not in seen:
            seen.add(worker_id)
            unique.append(worker)
    groups = []
    used_ids = set()
    used_devices = set()
    for _ in range(group_count):
        group = []
        group_devices = set()
        group_networks = set()
        for worker in unique:
            worker_id = worker["worker_id"]
            device = worker.get("device_fingerprint") or worker_id
            network = worker.get("network_group") or worker_id
            if worker_id in used_ids or device in used_devices:
                continue
            if device in group_devices or network in group_networks:
                continue
            group.append(worker)
            group_devices.add(device)
            group_networks.add(network)
            if len(group) == replicas:
                break
        if len(group) != replicas:
            raise ValueError(f"need {group_count} disjoint groups of {replicas} workers with unique devices and unique IP groups")
        groups.append(group)
        used_ids.update(item["worker_id"] for item in group)
        used_devices.update(item.get("device_fingerprint") or item["worker_id"] for item in group)
    return groups


def chunk_text(text: str, max_chars: int = 4000) -> list[str]:
    """Split text on paragraph/sentence/word boundaries; never return empty chunks."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if not isinstance(max_chars, int) or isinstance(max_chars, bool) or max_chars < 1:
        raise ValueError("max_chars must be a positive integer")
    if not text:
        return [""]
    chunks: list[str] = []
    remaining = text
    while len(remaining) > max_chars:
        boundary = max(
            remaining.rfind("\n\n", 0, max_chars),
            remaining.rfind(". ", 0, max_chars),
            remaining.rfind("! ", 0, max_chars),
            remaining.rfind("? ", 0, max_chars),
            remaining.rfind(" ", 0, max_chars),
        )
        if boundary <= 0:
            boundary = max_chars
        else:
            boundary += 1
        chunks.append(remaining[:boundary])
        remaining = remaining[boundary:]
    if remaining:
        chunks.append(remaining)
    return chunks
