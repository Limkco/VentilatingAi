"""Client-side prompt chunking and reversible, opt-in sensitive text masking."""
from __future__ import annotations

import re
from collections import OrderedDict

# These patterns are intentionally conservative and cover common direct identifiers.
# They are not a general-purpose DLP engine; users must inspect masked text themselves.
_PATTERNS = re.compile(
    r"(?P<email>[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,})"
    r"|(?P<api_key>\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9_]{20,})\b)"
    r"|(?P<phone>(?<!\w)(?:\+?\d[\d(). -]{7,}\d)(?!\w))",
    re.IGNORECASE,
)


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
    """Reserve disjoint groups of distinct Worker identities before any task is sent."""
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
    required = group_count * replicas
    if len(unique) < required:
        raise ValueError(f"need {required} distinct Workers; found {len(unique)}")
    return [unique[index * replicas:(index + 1) * replicas]
            for index in range(group_count)]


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
