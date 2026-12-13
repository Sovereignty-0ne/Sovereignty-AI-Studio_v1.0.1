from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

import pytest
from aiohttp import web

from gateway.main import owner_session_middleware


SIGNING_KEY = "gateway-test-owner-session-key-32-bytes-minimum"


def make_proof(
    capabilities: list[str],
    *,
    identity_id: str = "owner:test",
    expires_at: int | None = None,
) -> str:
    payload = {
        "session_id": "gateway-test-session",
        "identity_id": identity_id,
        "capabilities": capabilities,
        "mode": "offline",
        "expires_at": expires_at or int(time.time()) + 300,
    }
    encoded = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode()
    ).decode().rstrip("=")
    signature = hmac.new(
        SIGNING_KEY.encode(), encoded.encode("ascii"), hashlib.sha256
    ).digest()
    return encoded + "." + base64.urlsafe_b64encode(signature).decode().rstrip("=")


class FakeRequest(dict):
    def __init__(self, path: str, proof: str = "") -> None:
        super().__init__()
        self.path = path
        self.headers = (
            {"X-Sovereignty-Owner-Session": proof} if proof else {}
        )


async def _handler(request):
    return web.json_response({
        "ok": True,
        "identity_id": getattr(request.get("owner_session"), "identity_id", None),
    })


@pytest.mark.asyncio
async def test_gateway_requires_signed_owner_session_for_provider_routes(monkeypatch):
    monkeypatch.setenv("SOVEREIGN_OWNER_ID", "owner:test")
    monkeypatch.setenv("SOVEREIGN_SESSION_SIGNING_KEY", SIGNING_KEY)

    response = await owner_session_middleware(
        FakeRequest("/api/chat"), _handler
    )
    assert response.status == 401
    assert json.loads(response.text)["code"] == "OWNER_SESSION_INVALID"


@pytest.mark.asyncio
async def test_gateway_accepts_exact_owner_and_required_capability(monkeypatch):
    monkeypatch.setenv("SOVEREIGN_OWNER_ID", "owner:test")
    monkeypatch.setenv("SOVEREIGN_SESSION_SIGNING_KEY", SIGNING_KEY)

    request = FakeRequest(
        "/api/chat", make_proof(["ai.inference"])
    )
    response = await owner_session_middleware(request, _handler)
    assert response.status == 200
    assert json.loads(response.text) == {
        "ok": True,
        "identity_id": "owner:test",
    }


@pytest.mark.asyncio
async def test_gateway_rejects_role_claim_without_capability(monkeypatch):
    monkeypatch.setenv("SOVEREIGN_OWNER_ID", "owner:test")
    monkeypatch.setenv("SOVEREIGN_SESSION_SIGNING_KEY", SIGNING_KEY)

    request = FakeRequest(
        "/api/chat",
        make_proof(["health.read"]),
    )
    response = await owner_session_middleware(request, _handler)
    assert response.status == 403
    assert json.loads(response.text)["code"] == "OWNER_CAPABILITY_MISSING"


@pytest.mark.asyncio
async def test_gateway_rejects_different_owner_identity(monkeypatch):
    monkeypatch.setenv("SOVEREIGN_OWNER_ID", "owner:test")
    monkeypatch.setenv("SOVEREIGN_SESSION_SIGNING_KEY", SIGNING_KEY)

    request = FakeRequest(
        "/api/chat",
        make_proof(["ai.inference"], identity_id="other-owner"),
    )
    response = await owner_session_middleware(request, _handler)
    assert response.status == 403
    assert json.loads(response.text)["code"] == "OWNER_IDENTITY_MISMATCH"


@pytest.mark.asyncio
async def test_gateway_health_is_public_and_does_not_require_owner_session(monkeypatch):
    monkeypatch.delenv("SOVEREIGN_OWNER_ID", raising=False)
    monkeypatch.delenv("SOVEREIGN_SESSION_SIGNING_KEY", raising=False)

    response = await owner_session_middleware(
        FakeRequest("/health"), _handler
    )
    assert response.status == 200


@pytest.mark.asyncio
async def test_gateway_fails_explicitly_when_verifier_configuration_is_missing(monkeypatch):
    monkeypatch.setenv("SOVEREIGN_OWNER_ID", "owner:test")
    monkeypatch.delenv("SOVEREIGN_SESSION_SIGNING_KEY", raising=False)

    response = await owner_session_middleware(
        FakeRequest("/api/chat"), _handler
    )
    assert response.status == 503
    assert json.loads(response.text)["code"] == "OWNER_SESSION_VERIFIER_NOT_CONFIGURED"


@pytest.mark.asyncio
async def test_gateway_platform_connection_requires_its_own_capability(monkeypatch):
    monkeypatch.setenv("SOVEREIGN_OWNER_ID", "owner:test")
    monkeypatch.setenv("SOVEREIGN_SESSION_SIGNING_KEY", SIGNING_KEY)

    allowed = FakeRequest(
        "/api/platforms/twitch/connect",
        make_proof(["platform.connect"]),
    )
    response = await owner_session_middleware(allowed, _handler)
    assert response.status == 200

    denied = FakeRequest(
        "/api/platforms/twitch/connect",
        make_proof(["ai.inference"]),
    )
    response = await owner_session_middleware(denied, _handler)
    assert response.status == 403
    assert json.loads(response.text)["code"] == "OWNER_CAPABILITY_MISSING"
