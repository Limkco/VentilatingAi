"""Small shared-secret authenticated HTTP mesh used by the two-coordinator MVP.

For internet deployments, use HTTPS and a unique high-entropy federation secret. The
secret identifies one configured trust domain; it is not a public network identity system.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import ssl
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .crypto import canonical_json


class FederationError(RuntimeError):
    pass


def read_seeds(path: Path | None) -> list[str]:
    if path is None:
        return []
    seeds = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        value = raw.split("#", 1)[0].strip().rstrip("/")
        if not value:
            continue
        parsed = urlsplit(value)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError(f"invalid seed URL: {value}")
        if value not in seeds:
            seeds.append(value)
    return seeds


def _signature(secret: str, method: str, target: str, timestamp: str, nonce: str, body: bytes) -> str:
    message = "\n".join((method.upper(), target, timestamp, nonce, hashlib.sha256(body).hexdigest())).encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def federation_headers(secret: str, method: str, target: str, body: bytes, peer_id: str) -> dict[str, str]:
    timestamp = str(int(time.time()))
    nonce = secrets.token_hex(16)
    return {
        "X-VAI-Federation-ID": peer_id,
        "X-VAI-Federation-Timestamp": timestamp,
        "X-VAI-Federation-Nonce": nonce,
        "X-VAI-Federation-Signature": _signature(secret, method, target, timestamp, nonce, body),
    }


def verify_federation_request(secret: str, method: str, target: str, headers, body: bytes) -> tuple[str, str]:
    timestamp = headers.get("X-VAI-Federation-Timestamp", "")
    nonce = headers.get("X-VAI-Federation-Nonce", "")
    signature = headers.get("X-VAI-Federation-Signature", "")
    try:
        if abs(time.time() - int(timestamp)) > 90 or len(nonce) < 16:
            raise FederationError("stale or malformed federation request")
    except ValueError as exc:
        raise FederationError("invalid federation timestamp") from exc
    expected = _signature(secret, method, target, timestamp, nonce, body)
    if not hmac.compare_digest(expected, signature):
        raise FederationError("federation signature verification failed")
    return timestamp, nonce


def post_json(base_url: str, path: str, payload: dict, secret: str, peer_id: str, timeout=3.0):
    body = canonical_json(payload)
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    headers.update(federation_headers(secret, "POST", path, body, peer_id))
    request = Request(base_url.rstrip("/") + path, data=body, method="POST", headers=headers)
    context = ssl.create_default_context()
    try:
        with urlopen(request, timeout=timeout, context=context) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        try:
            message = json.loads(exc.read().decode("utf-8")).get("error", str(exc))
        except Exception:
            message = str(exc)
        raise FederationError(f"peer {base_url} returned HTTP {exc.code}: {message}") from exc
    except (URLError, TimeoutError) as exc:
        raise FederationError(f"peer {base_url} unavailable: {exc}") from exc
