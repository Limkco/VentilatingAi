"""Explicit request/response protocol negotiation."""
from __future__ import annotations

PROTOCOL_VERSION=1
SUPPORTED_PROTOCOLS=(PROTOCOL_VERSION,)


def parse_protocol(value):
    try:
        return int(value)
    except (TypeError,ValueError):
        return None


def compatibility_error(value):
    supplied=parse_protocol(value)
    if supplied==PROTOCOL_VERSION:
        return None
    if supplied is None:
        return {"code":"protocol_required","error":"protocol version header is required; upgrade the client or Worker",
                "required_protocol":PROTOCOL_VERSION,"supported_protocols":list(SUPPORTED_PROTOCOLS)}
    return {"code":"protocol_incompatible","error":f"protocol {supplied} is not supported; upgrade the client, Worker, or Coordinator",
            "required_protocol":PROTOCOL_VERSION,"supported_protocols":list(SUPPORTED_PROTOCOLS)}
