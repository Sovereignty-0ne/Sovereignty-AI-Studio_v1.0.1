"""Signed session authorization for unprivileged AI consumers.

The assistant must receive a session proof issued by the local authority. A
session id, agent label, branch name, or environment variable is never treated
as proof of authority.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import time
from dataclasses import dataclass


class SessionAuthorizationError(ValueError):
    """Raised when a session proof is absent, invalid, or expired."""


@dataclass(frozen=True, slots=True)
class SessionAuthorization:
    session_id: str
    identity_id: str
    capabilities: frozenset[str]
    branch: str | None
    mode: str
    expires_at: int

    def allows(self, capability: str) -> bool:
        return capability in self.capabilities


_B64URL_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _decode_base64url(value: str, label: str) -> bytes:
    if not isinstance(value, str) or not _B64URL_RE.fullmatch(value):
        raise SessionAuthorizationError(f"invalid session proof {label} encoding")
    try:
        decoded = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (ValueError, TypeError) as exc:
        raise SessionAuthorizationError(f"invalid session proof {label} encoding") from exc
    canonical = base64.urlsafe_b64encode(decoded).rstrip(b"=").decode("ascii")
    if canonical != value:
        raise SessionAuthorizationError(f"invalid session proof {label} encoding")
    return decoded


def verify_session_proof(
    proof: str,
    *,
    secret: bytes | None = None,
    now: int | None = None,
) -> SessionAuthorization:
    """Verify the same bounded HMAC owner-session contract as the Node bridge."""
    if not isinstance(proof, str) or not proof or len(proof) > 8192:
        raise SessionAuthorizationError("missing or malformed session proof")
    parts = proof.split(".")
    if len(parts) != 2:
        raise SessionAuthorizationError("missing or malformed session proof")

    if secret is None:
        raw = os.environ.get("SOVEREIGN_SESSION_SIGNING_KEY")
        if not raw:
            raise SessionAuthorizationError("session verification key unavailable")
        secret = raw.encode("utf-8")
    if not isinstance(secret, bytes) or len(secret) < 32:
        raise SessionAuthorizationError("session verification key unavailable")

    encoded_payload, encoded_signature = parts
    payload_bytes = _decode_base64url(encoded_payload, "payload")
    actual_signature = _decode_base64url(encoded_signature, "signature")
    expected_signature = hmac.new(
        secret, encoded_payload.encode("ascii"), hashlib.sha256
    ).digest()
    if len(actual_signature) != len(expected_signature) or not hmac.compare_digest(
        expected_signature, actual_signature
    ):
        raise SessionAuthorizationError("invalid session proof signature")

    try:
        payload = json.loads(payload_bytes.decode("utf-8"))
    except (ValueError, TypeError, UnicodeDecodeError) as exc:
        raise SessionAuthorizationError("invalid session proof payload") from exc

    if not isinstance(payload, dict):
        raise SessionAuthorizationError("invalid session proof payload")
    required = {"session_id", "identity_id", "capabilities", "mode", "expires_at"}
    if not required.issubset(payload):
        raise SessionAuthorizationError("session proof missing required claims")
    if not isinstance(payload["session_id"], str) or not payload["session_id"]:
        raise SessionAuthorizationError("invalid session identity claims")
    if not isinstance(payload["identity_id"], str) or not payload["identity_id"]:
        raise SessionAuthorizationError("invalid session identity claims")
    capabilities = payload["capabilities"]
    if not isinstance(capabilities, list) or any(
        not isinstance(item, str) or not item for item in capabilities
    ):
        raise SessionAuthorizationError("invalid capability claims")
    if payload["mode"] not in {"offline", "hybrid", "online"}:
        raise SessionAuthorizationError("unsupported session mode")
    expires_at = payload["expires_at"]
    if type(expires_at) is not int or not 0 <= expires_at <= (2**53 - 1):
        raise SessionAuthorizationError("invalid session expiry claim")

    current = int(time.time()) if now is None else now
    if expires_at <= current:
        raise SessionAuthorizationError("session proof expired")
    branch = payload.get("branch")
    if not isinstance(branch, str):
        branch = None

    return SessionAuthorization(
        session_id=payload["session_id"],
        identity_id=payload["identity_id"],
        capabilities=frozenset(capabilities),
        branch=branch,
        mode=payload["mode"],
        expires_at=expires_at,
    )
