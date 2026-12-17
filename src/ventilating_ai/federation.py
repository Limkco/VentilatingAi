"""Pinned Ed25519 identities and replay-protected coordinator federation."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import ssl
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .crypto import canonical_json, load_ed25519_public, public_pem
from .protocol import PROTOCOL_VERSION


class FederationError(RuntimeError):
    pass


@dataclass(frozen=True)
class Seed:
    url: str
    coordinator_id: str | None = None
    fingerprint: str | None = None


def public_key_fingerprint(public_key_pem: str) -> str:
    key = load_ed25519_public(public_key_pem)
    der = key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return hashlib.sha256(der).hexdigest()


def normalize_fingerprint(value: str) -> str:
    value = value.strip().lower()
    if value.startswith("sha256:"):
        value = value[7:]
    if len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError("fingerprint must be a SHA-256 hex digest")
    return value


def read_seed_entries(path: Path | None) -> list[Seed]:
    if path is None:
        return []
    result: list[Seed] = []
    seen = set()
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        url = parts[0].rstrip("/")
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError(f"invalid seed URL at {path}:{line_no}")
        if len(parts) not in (1, 3):
            raise ValueError(f"seed line {line_no} must be URL COORDINATOR_ID SHA256_FINGERPRINT")
        entry = Seed(url, parts[1] if len(parts) == 3 else None,
                     normalize_fingerprint(parts[2]) if len(parts) == 3 else None)
        if url not in seen:
            seen.add(url)
            result.append(entry)
    return result


def read_seeds(path: Path | None) -> list[str]:
    return [entry.url for entry in read_seed_entries(path)]


def _message(method: str, target: str, timestamp: str, nonce: str, body: bytes) -> bytes:
    return "\n".join((method.upper(), target, timestamp, nonce, hashlib.sha256(body).hexdigest())).encode()


def federation_headers(private_key: Ed25519PrivateKey, method: str, target: str,
                       body: bytes, coordinator_id: str) -> dict[str, str]:
    timestamp = str(int(time.time()))
    nonce = secrets.token_hex(16)
    pub = public_pem(private_key.public_key())
    signature = private_key.sign(_message(method, target, timestamp, nonce, body))
    return {
        "X-VAI-Federation-ID": coordinator_id,
        "X-VAI-Federation-Timestamp": timestamp,
        "X-VAI-Federation-Nonce": nonce,
        "X-VAI-Federation-Public-Key": base64.b64encode(pub.encode()).decode(),
        "X-VAI-Federation-Signature": base64.b64encode(signature).decode(),
    }


def verify_federation_request(method: str, target: str, headers, body: bytes,
                              expected_fingerprint: str) -> tuple[str, str]:
    timestamp = headers.get("X-VAI-Federation-Timestamp", "")
    nonce = headers.get("X-VAI-Federation-Nonce", "")
    try:
        if abs(time.time() - int(timestamp)) > 90 or len(nonce) < 16:
            raise FederationError("stale or malformed federation request")
        public_pem_value = base64.b64decode(headers.get("X-VAI-Federation-Public-Key", ""), validate=True).decode()
        signature = base64.b64decode(headers.get("X-VAI-Federation-Signature", ""), validate=True)
        if public_key_fingerprint(public_pem_value) != normalize_fingerprint(expected_fingerprint):
            raise FederationError("coordinator public-key fingerprint mismatch")
        load_ed25519_public(public_pem_value).verify(signature, _message(method, target, timestamp, nonce, body))
    except (ValueError, InvalidSignature, UnicodeDecodeError) as exc:
        raise FederationError("coordinator signature verification failed") from exc
    return timestamp, nonce


def load_or_create_federation_key(directory: Path) -> Ed25519PrivateKey:
    directory.mkdir(parents=True, exist_ok=True)
    private_path = directory / "federation_private.pem"
    if private_path.exists():
        key = serialization.load_pem_private_key(private_path.read_bytes(), password=None)
        if not isinstance(key, Ed25519PrivateKey):
            raise ValueError(f"unexpected federation key in {private_path}")
        return key
    key = Ed25519PrivateKey.generate()
    private_path.write_bytes(key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    os.chmod(private_path, 0o600)
    (directory / "federation_public.pem").write_text(public_pem(key.public_key()), encoding="ascii")
    return key


def verify_coordinator_pin(base_url: str, expected_fingerprint: str | None, ca_cert=None, timeout=3.0, expected_id=None):
    if expected_fingerprint is None:
        host = urlsplit(base_url).hostname
        if host not in ("127.0.0.1", "localhost", "::1"):
            raise FederationError("remote seed is missing a pinned public-key fingerprint")
        return
    context = ssl.create_default_context(cafile=str(ca_cert) if ca_cert else None)
    req = Request(base_url.rstrip("/") + "/v1/coordinator/public-key", headers={"Accept": "application/json","X-VAI-Protocol":str(PROTOCOL_VERSION)})
    try:
        with urlopen(req, timeout=timeout, context=context) as response:
            payload = json.loads(response.read().decode())
        if expected_id and payload.get("coordinator_id")!=expected_id:
            raise FederationError(f"coordinator ID mismatch for {base_url}; check the seed list")
        if public_key_fingerprint(payload["public_key"]) != normalize_fingerprint(expected_fingerprint):
            raise FederationError(f"coordinator identity mismatch for {base_url}; check the seed fingerprint")
    except (HTTPError, URLError, TimeoutError, KeyError, ValueError) as exc:
        if isinstance(exc, FederationError):
            raise
        raise FederationError(f"cannot verify coordinator identity at {base_url}: {exc}") from exc


def post_json(base_url: str, path: str, payload: dict, private_key: Ed25519PrivateKey,
              coordinator_id: str, timeout=3.0):
    body = canonical_json(payload)
    headers = {"Content-Type": "application/json", "Accept": "application/json",
               "X-VAI-Protocol":str(PROTOCOL_VERSION)}
    headers.update(federation_headers(private_key, "POST", path, body, coordinator_id))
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
