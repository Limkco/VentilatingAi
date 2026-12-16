"""P2 TEE provider interface stub. No hardware backend is implemented in this MVP."""
from __future__ import annotations
from typing import Protocol


class TEEUnavailable(RuntimeError):
    pass


class TEEProvider(Protocol):
    def attest(self, measurement: str) -> dict:
        """Return a verifiable attestation bound to the expected code measurement."""
        ...

    def execute(self, sealed_task: bytes, attestation: dict) -> bytes:
        """Execute only inside a validated confidential environment."""
        ...


class UnsupportedTEEProvider:
    """Fail-closed placeholder; never forwards the task to ordinary worker memory."""

    def attest(self, measurement: str) -> dict:
        raise TEEUnavailable("P2 TEE execution is not implemented")

    def execute(self, sealed_task: bytes, attestation: dict) -> bytes:
        raise TEEUnavailable("P2 TEE execution is not implemented")
