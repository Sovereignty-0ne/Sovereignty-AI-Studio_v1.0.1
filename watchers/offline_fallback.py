"""Owner-approved offline fallback policy; never a live registry advertisement.

The verifier must resolve and cryptographically verify the referenced company
approval record. This module validates the immutable claims and does not mint
or synthesize approval evidence.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
import re
from typing import Any

_REQUIRED_POLICY = {
    "policy_id",
    "policy_version",
    "approval_id",
    "approved_by",
    "approved_at_utc",
    "condition",
    "model_id",
    "approval_record_ref",
}
_REQUIRED_VERIFIED_CLAIMS = {
    "policy_id",
    "policy_version",
    "approval_id",
    "approved_by",
    "approved_at_utc",
    "condition",
    "model_id",
    "record_digest",
}
_RFC3339_UTC = re.compile(
    r"^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}(?:\\.\\d+)?Z$"
)


class OfflineFallbackDenied(PermissionError):
    """Raised when an offline fallback lacks verifiable owner approval."""


@dataclass(frozen=True, slots=True)
class VerifiedOfflineFallback:
    policy_id: str
    policy_version: str
    approval_id: str
    approved_by: str
    approved_at_utc: str
    condition: str
    model_id: str
    approval_record_ref: str
    record_digest: str


def _required_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value or value.strip() != value:
        raise OfflineFallbackDenied(f"{field} must be a non-empty canonical string")
    return value


def verify_offline_fallback_policy(
    policy: Mapping[str, Any],
    *,
    runtime_condition: str,
    approval_record_verifier: Callable[[Mapping[str, Any]], Mapping[str, Any]] | None,
    now: datetime | None = None,
) -> VerifiedOfflineFallback:
    """Verify a separately approved fallback policy against its actual record."""
    if not isinstance(policy, Mapping) or set(policy) != _REQUIRED_POLICY:
        raise OfflineFallbackDenied("fallback policy schema is missing or contains unknown fields")
    if runtime_condition != "offline" or policy.get("condition") != "offline":
        raise OfflineFallbackDenied("offline fallback is valid only under the exact offline condition")
    if not callable(approval_record_verifier):
        raise OfflineFallbackDenied("company approval-record verifier is not configured")

    for field in _REQUIRED_POLICY:
        _required_text(policy[field], field)
    timestamp = policy["approved_at_utc"]
    if not _RFC3339_UTC.fullmatch(timestamp):
        raise OfflineFallbackDenied("approved_at_utc must be an immutable RFC3339 UTC timestamp")
    try:
        approved_at = datetime.fromisoformat(timestamp[:-1] + "+00:00")
    except ValueError as exc:
        raise OfflineFallbackDenied("approved_at_utc is not a valid RFC3339 timestamp") from exc
    if approved_at.utcoffset() != timezone.utc.utcoffset(approved_at):
        raise OfflineFallbackDenied("approved_at_utc must use UTC")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise OfflineFallbackDenied("verification clock must be timezone-aware")
    if approved_at > current.astimezone(timezone.utc):
        raise OfflineFallbackDenied("approval timestamp is in the future")

    try:
        claims = approval_record_verifier(dict(policy))
    except Exception as exc:
        raise OfflineFallbackDenied("company approval record could not be verified") from exc
    if not isinstance(claims, Mapping) or set(claims) != _REQUIRED_VERIFIED_CLAIMS:
        raise OfflineFallbackDenied("verified approval record claims are incomplete or malformed")

    for field in (
        "policy_id", "policy_version", "approval_id", "approved_by",
        "approved_at_utc", "condition", "model_id",
    ):
        if claims[field] != policy[field]:
            raise OfflineFallbackDenied(f"approval record does not bind exact {field}")
    record_digest = _required_text(claims["record_digest"], "record_digest")
    return VerifiedOfflineFallback(
        policy_id=policy["policy_id"],
        policy_version=policy["policy_version"],
        approval_id=policy["approval_id"],
        approved_by=policy["approved_by"],
        approved_at_utc=timestamp,
        condition="offline",
        model_id=policy["model_id"],
        approval_record_ref=policy["approval_record_ref"],
        record_digest=record_digest,
    )
