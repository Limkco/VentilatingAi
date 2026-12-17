"""JSON HTTP client with per-request Ed25519 authentication and optional TLS CA pinning."""
from __future__ import annotations

import json
import secrets
import ssl
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .crypto import b64, canonical_json, digest
from .protocol import PROTOCOL_VERSION
from .error_codes import format_http_error


class ApiClientError(RuntimeError):
    pass


def auth_headers(method, target, body: bytes, role: str, key_id: str, signing_key):
    timestamp = str(int(time.time()))
    nonce = secrets.token_hex(16)
    fields = {
        "role": role,
        "key_id": key_id,
        "method": method.upper(),
        "target": target,
        "timestamp": timestamp,
        "nonce": nonce,
        "body_digest": digest(body),
    }
    return {
        "X-VAI-Role": role,
        "X-VAI-Key-Id": key_id,
        "X-VAI-Timestamp": timestamp,
        "X-VAI-Nonce": nonce,
        "X-VAI-Signature": b64(signing_key.sign(canonical_json(fields))),
    }


def request_json(base_url: str, method: str, path: str, payload=None, *, identity=None, ca_cert=None):
    data = b"" if payload is None else canonical_json(payload)
    headers = {"Content-Type": "application/json", "Accept": "application/json",
               "X-VAI-Protocol":str(PROTOCOL_VERSION)}
    if identity is not None:
        role, key_id, signing_key = identity
        headers.update(auth_headers(method, path, data, role, key_id, signing_key))
    request = Request(base_url.rstrip("/") + path, data=data if method.upper() not in ("GET", "HEAD") else None,
                      method=method, headers=headers)
    context = ssl.create_default_context(cafile=str(ca_cert) if ca_cert else None)
    try:
        with urlopen(request, timeout=15, context=context) as response:
            raw = response.read()
            return response.status, json.loads(raw.decode("utf-8")) if raw else {}
    except HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode("utf-8"))
        except Exception:
            detail = {"error": str(exc)}
        raise ApiClientError(format_http_error(exc.code,detail.get("error",detail))) from exc
    except (URLError, TimeoutError) as exc:
        raise ApiClientError(f"VAI-1503 Coordinator connection failed: {exc}") from exc
