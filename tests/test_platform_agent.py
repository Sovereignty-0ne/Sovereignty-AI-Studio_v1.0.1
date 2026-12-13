import asyncio

import pytest

from agents.judge_agent.judge import JudgeAgent
from agents.platform_agent import platform_manager


class FakeConnector:
    def __init__(self):
        self.connected = False
        self.sent = []

    async def connect(self):
        self.connected = True

    async def disconnect(self):
        self.connected = False

    async def send_message(self, text, channel=None):
        self.sent.append((text, channel))

    async def read_chat(self):
        if False:
            yield {}


@pytest.mark.asyncio
async def test_platform_agent_does_not_connect_external_services_on_start(monkeypatch):
    connector = FakeConnector()
    monkeypatch.setattr(platform_manager, "_build_connectors", lambda: {"twitch": connector})
    agent = platform_manager.PlatformAgent(JudgeAgent())

    await agent.start()

    assert connector.connected is False


@pytest.mark.asyncio
async def test_platform_connect_send_disconnect_are_explicit_operations(monkeypatch):
    connector = FakeConnector()
    monkeypatch.setattr(platform_manager, "_build_connectors", lambda: {"twitch": connector})
    agent = platform_manager.PlatformAgent(JudgeAgent())

    ok, result = await agent.connect_platform("twitch")
    assert (ok, result) == (True, "CONNECTED")
    assert connector.connected is True

    ok, result = await agent.send_to("twitch", "owner-approved message", "channel-1")
    assert (ok, result) == (True, "SENT")
    assert connector.sent == [("owner-approved message", "channel-1")]

    ok, result = await agent.disconnect_platform("twitch")
    assert (ok, result) == (True, "DISCONNECTED")
    assert connector.connected is False


@pytest.mark.asyncio
async def test_unknown_or_unconfigured_platform_is_not_connected(monkeypatch):
    monkeypatch.setattr(platform_manager, "_build_connectors", lambda: {})
    agent = platform_manager.PlatformAgent(JudgeAgent())

    assert await agent.connect_platform("google") == (False, "UNKNOWN_PLATFORM")
    assert await agent.connect_platform("twitch") == (False, "PLATFORM_NOT_CONFIGURED")
