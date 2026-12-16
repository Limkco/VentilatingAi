"""Small cryptographic building blocks for the local MVP protocol."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa, ed25519
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def canonical_json(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def unb64(value: str) -> bytes:
    return base64.b64decode(value.encode("ascii"), validate=True)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_or_create_rsa(directory: Path) -> rsa.RSAPrivateKey:
    directory.mkdir(parents=True, exist_ok=True)
    private_path = directory / "encryption_private.pem"
    public_path = directory / "encryption_public.pem"
    if private_path.exists():
        key = serialization.load_pem_private_key(private_path.read_bytes(), password=None)
        if not isinstance(key, rsa.RSAPrivateKey):
            raise ValueError(f"Unexpected encryption key in {private_path}")
        return key
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ))
    os.chmod(private_path, 0o600)
    public_path.write_bytes(key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    ))
    os.chmod(public_path, 0o644)
    return key


def load_or_create_signing(directory: Path) -> ed25519.Ed25519PrivateKey:
    directory.mkdir(parents=True, exist_ok=True)
    private_path = directory / "signing_private.pem"
    public_path = directory / "signing_public.pem"
    if private_path.exists():
        key = serialization.load_pem_private_key(private_path.read_bytes(), password=None)
        if not isinstance(key, ed25519.Ed25519PrivateKey):
            raise ValueError(f"Unexpected signing key in {private_path}")
        return key
    key = ed25519.Ed25519PrivateKey.generate()
    private_path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ))
    os.chmod(private_path, 0o600)
    public_path.write_bytes(key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    ))
    os.chmod(public_path, 0o644)
    return key


def public_pem(key: Any) -> str:
    return key.public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")


def load_rsa_public(pem: str) -> rsa.RSAPublicKey:
    key = serialization.load_pem_public_key(pem.encode("ascii"))
    if not isinstance(key, rsa.RSAPublicKey):
        raise ValueError("Expected an RSA public key")
    return key


def load_ed25519_public(pem: str) -> ed25519.Ed25519PublicKey:
    key = serialization.load_pem_public_key(pem.encode("ascii"))
    if not isinstance(key, ed25519.Ed25519PublicKey):
        raise ValueError("Expected an Ed25519 public key")
    return key


def encrypt_for_worker(plaintext: bytes, task_id: str, worker_id: str, public_key: rsa.RSAPublicKey) -> dict[str, str]:
    data_key = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(12)
    aad = f"{task_id}:{worker_id}:input:v1".encode()
    ciphertext = AESGCM(data_key).encrypt(nonce, plaintext, aad)
    wrapped_key = public_key.encrypt(
        data_key,
        padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None),
    )
    return {"nonce": b64(nonce), "ciphertext": b64(ciphertext), "wrapped_key": b64(wrapped_key)}


def decrypt_worker_envelope(envelope: dict[str, str], task_id: str, worker_id: str, private_key: rsa.RSAPrivateKey) -> bytes:
    data_key = private_key.decrypt(
        unb64(envelope["wrapped_key"]),
        padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None),
    )
    aad = f"{task_id}:{worker_id}:input:v1".encode()
    return AESGCM(data_key).decrypt(unb64(envelope["nonce"]), unb64(envelope["ciphertext"]), aad)


def encrypt_for_client(plaintext: bytes, task_id: str, public_key: rsa.RSAPublicKey) -> dict[str, str]:
    data_key = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(12)
    ciphertext = AESGCM(data_key).encrypt(nonce, plaintext, f"{task_id}:result:v1".encode())
    wrapped_key = public_key.encrypt(
        data_key,
        padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None),
    )
    return {"nonce": b64(nonce), "ciphertext": b64(ciphertext), "wrapped_key": b64(wrapped_key)}


def decrypt_client_result(envelope: dict[str, str], task_id: str, private_key: rsa.RSAPrivateKey) -> bytes:
    data_key = private_key.decrypt(
        unb64(envelope["wrapped_key"]),
        padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None),
    )
    return AESGCM(data_key).decrypt(
        unb64(envelope["nonce"]), unb64(envelope["ciphertext"]), f"{task_id}:result:v1".encode()
    )
