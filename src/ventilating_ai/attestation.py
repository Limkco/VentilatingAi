"""Fail-closed certificate-chain and measurement validation for attestation proofs.

This module verifies signed claims; it does not establish that a proof came from real
TEE hardware unless its trust roots and proof format are provisioned by a hardware
vendor. Simulated proofs are explicitly marked and are never accepted by default.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Iterable

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa
from cryptography.x509.oid import NameOID

from .crypto import canonical_json, unb64


class AttestationError(ValueError):
    """Attestation could not be trusted or did not satisfy policy."""


@dataclass(frozen=True)
class AttestationResult:
    measurement: str
    simulated: bool
    issued_at: int
    signer_subject: str


def load_pem_certificates(values: Iterable[str | bytes]) -> list[x509.Certificate]:
    certs = []
    for value in values:
        raw = value.encode("ascii") if isinstance(value, str) else value
        blocks = re.findall(rb"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", raw, re.DOTALL)
        if not blocks:
            raise AttestationError("invalid PEM certificate in attestation chain")
        try:
            certs.extend(x509.load_pem_x509_certificate(block) for block in blocks)
        except ValueError as exc:
            raise AttestationError("invalid PEM certificate in attestation chain") from exc
    return certs


def _verify_signature(public_key, signature: bytes, message: bytes, algorithm, rsa_padding=None) -> None:
    try:
        if isinstance(public_key, rsa.RSAPublicKey):
            public_key.verify(signature, message, rsa_padding or padding.PKCS1v15(), algorithm)
        elif isinstance(public_key, ec.EllipticCurvePublicKey):
            public_key.verify(signature, message, ec.ECDSA(algorithm))
        elif isinstance(public_key, ed25519.Ed25519PublicKey):
            public_key.verify(signature, message)
        else:
            raise AttestationError("unsupported public-key algorithm in certificate chain")
    except InvalidSignature as exc:
        raise AttestationError("certificate or attestation signature is invalid") from exc


def _verify_cert(child: x509.Certificate, issuer: x509.Certificate) -> None:
    if child.issuer != issuer.subject:
        raise AttestationError("certificate issuer does not match next chain certificate")
    issuer_key = issuer.public_key()
    cert_padding = getattr(child, "signature_algorithm_parameters", None)
    _verify_signature(issuer_key, child.signature, child.tbs_certificate_bytes,
                      child.signature_hash_algorithm, cert_padding)


def _check_validity(cert: x509.Certificate, now: float) -> None:
    # cryptography 42+ supports UTC-aware certificate validity accessors.
    before = getattr(cert, "not_valid_before_utc", None)
    after = getattr(cert, "not_valid_after_utc", None)
    if before is None:
        before = cert.not_valid_before.replace(tzinfo=__import__("datetime").timezone.utc)
        after = cert.not_valid_after.replace(tzinfo=__import__("datetime").timezone.utc)
    from datetime import datetime, timezone
    instant = datetime.fromtimestamp(now, timezone.utc)
    if instant < before or instant > after:
        raise AttestationError("certificate is outside its validity period")


def verify_attestation(
    proof: dict,
    trusted_roots: Iterable[str | bytes],
    allowed_measurements: set[str] | frozenset[str],
    expected_nonce: str,
    *,
    allow_simulated: bool = False,
    now: float | None = None,
    max_age_seconds: int = 300,
) -> AttestationResult:
    """Validate proof signature, trust path, freshness and allowlisted measurement.

    `proof` keys: chain (PEM leaf first, excluding configured trust root is allowed),
    measurement, nonce, issued_at, signature (base64), and optional simulated bool.
    The leaf key signs canonical JSON of all claims except `signature`.
    """
    if not isinstance(proof, dict):
        raise AttestationError("attestation proof must be an object")
    simulated = proof.get("simulated", False)
    if not isinstance(simulated, bool) or (simulated and not allow_simulated):
        raise AttestationError("simulated attestation is not trusted by this policy")
    chain_pem = proof.get("chain")
    if not isinstance(chain_pem, list) or not chain_pem:
        raise AttestationError("attestation certificate chain is missing")
    chain = load_pem_certificates(chain_pem)
    roots = load_pem_certificates(trusted_roots)
    if not roots:
        raise AttestationError("no attestation trust roots configured")

    trust_by_der = {cert.public_bytes(serialization.Encoding.DER): cert for cert in roots}
    root_match_index = next((i for i, cert in enumerate(chain)
                             if cert.public_bytes(serialization.Encoding.DER) in trust_by_der), None)
    if root_match_index is None:
        # A chain can omit the anchor, but it must terminate at a trusted subject/key.
        last = chain[-1]
        anchor = next((root for root in roots
                       if last.issuer == root.subject), None)
        if anchor is None:
            raise AttestationError("certificate chain does not terminate at a configured trust root")
        chain.append(anchor)
    else:
        chain = chain[:root_match_index + 1]

    instant = time.time() if now is None else now
    for cert in chain:
        _check_validity(cert, instant)
    try:
        if chain[0].extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
            raise AttestationError("attestation signer certificate must not be a CA")
    except x509.ExtensionNotFound as exc:
        raise AttestationError("attestation signer lacks basic constraints") from exc
    try:
        signer_usage = chain[0].extensions.get_extension_for_class(x509.KeyUsage).value
        if not signer_usage.digital_signature:
            raise AttestationError("attestation signer is not permitted to sign claims")
    except x509.ExtensionNotFound:
        pass
    for index in range(len(chain) - 1):
        issuer = chain[index + 1]
        try:
            constraints = issuer.extensions.get_extension_for_class(x509.BasicConstraints).value
            if not constraints.ca:
                raise AttestationError("non-CA certificate used as an issuer")
            ca_below = sum(1 for cert in chain[1:index + 1]
                           if cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca)
            if constraints.path_length is not None and ca_below > constraints.path_length:
                raise AttestationError("certificate chain exceeds CA path length constraint")
        except x509.ExtensionNotFound as exc:
            raise AttestationError("issuer certificate lacks CA basic constraints") from exc
        try:
            key_usage = issuer.extensions.get_extension_for_class(x509.KeyUsage).value
            if not key_usage.key_cert_sign:
                raise AttestationError("issuer certificate is not permitted to sign certificates")
        except x509.ExtensionNotFound:
            pass
        _verify_cert(chain[index], issuer)
    root = chain[-1]
    if root.public_bytes(serialization.Encoding.DER) not in trust_by_der:
        raise AttestationError("certificate chain anchor is not trusted")
    if root.issuer == root.subject:
        _verify_cert(root, root)

    measurement = proof.get("measurement")
    nonce = proof.get("nonce")
    issued_at = proof.get("issued_at")
    if not isinstance(measurement, str) or measurement not in allowed_measurements:
        raise AttestationError("TEE measurement is not allowlisted")
    if not isinstance(nonce, str) or nonce != expected_nonce:
        raise AttestationError("attestation nonce does not match the challenge")
    if not isinstance(issued_at, int) or isinstance(issued_at, bool):
        raise AttestationError("attestation issued_at must be an integer timestamp")
    if abs(instant - issued_at) > max_age_seconds:
        raise AttestationError("attestation proof is stale")

    claims = {key: value for key, value in proof.items() if key != "signature"}
    try:
        signature = unb64(proof.get("signature", ""))
        _verify_signature(chain[0].public_key(), signature, canonical_json(claims), hashes.SHA256())
    except (ValueError, TypeError, AttributeError) as exc:
        raise AttestationError("attestation signature encoding is invalid") from exc
    subject = chain[0].subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    return AttestationResult(measurement, simulated, issued_at,
                             subject[0].value if subject else chain[0].subject.rfc4514_string())
