"""Platform Agent — manages streaming platform connections.

Connects to one or more streaming platforms (Twitch, YouTube, Kick, X) and
routes incoming chat messages to the event bus.  All connections are managed
under Judge supervision.
"""

import asyncio
import logging
import os
from typing import Any, Dict, List, Optional

from platform_connectors.base import PlatformConnector

logger = logging.getLogger(__name__)


def _build_connectors() -> Dict[str, PlatformConnector]:
    """Build connector instances based on available environment variables."""
    connectors: Dict[str, PlatformConnector] = {}

    if os.getenv("TWITCH_CHANNEL"):
        try:
            from platform_connectors.twitch import TwitchConnector
            connectors["twitch"] = TwitchConnector()
        except Exception as exc:
            logger.warning("Twitch connector unavailable: %s", exc)

    if os.getenv("YOUTUBE_STREAM_ID") and os.getenv("YOUTUBE_API_KEY"):
        try:
            from platform_connectors.youtube import YouTubeConnector
            connectors["youtube"] = YouTubeConnector()
        except Exception as exc:
            logger.warning("YouTube connector unavailable: %s", exc)

    if os.getenv("KICK_CHANNEL"):
        try:
            from platform_connectors.kick import KickConnector
            connectors["kick"] = KickConnector()
        except Exception as exc:
            logger.warning("Kick connector unavailable: %s", exc)

    if os.getenv("X_BEARER_TOKEN"):
        try:
            from platform_connectors.x_connector import XConnector
            connectors["x"] = XConnector()
        except Exception as exc:
            logger.warning("X connector unavailable: %s", exc)

    return connectors


class PlatformAgent:
    """Manages multiple platform connectors under Judge supervision."""

    AGENT_ID = "platform_agent"

    def __init__(self, judge: Any) -> None:
        self._judge = judge
        self._connectors: Dict[str, PlatformConnector] = {}
        self._tasks: Dict[str, asyncio.Task] = {}

    async def start(self) -> None:
        """Keep all external platform connections idle until owner-authorized."""
        logger.info("PlatformAgent: external connections remain idle pending explicit owner request")

    async def connect_platform(self, name: str) -> tuple[bool, str]:
        """Connect one configured platform after the gateway verifies platform.connect."""
        if name not in {"twitch", "youtube", "kick", "x"}:
            return False, "UNKNOWN_PLATFORM"
        if name in self._connectors:
            return True, "ALREADY_CONNECTED"
        connector = _build_connectors().get(name)
        if connector is None:
            return False, "PLATFORM_NOT_CONFIGURED"
        task = {"resource": f"platform:{name}", "action": "connect"}
        approved, reason = await self._judge.approve_task(self.AGENT_ID, task)
        if not approved:
            return False, f"JUDGE_DENIED:{reason}"
        try:
            await connector.connect()
            self._connectors[name] = connector
            self._tasks[name] = asyncio.create_task(
                self._listen(name, connector), name=f"platform-{name}"
            )
            logger.info("PlatformAgent: owner-authorized connection established for %s", name)
            return True, "CONNECTED"
        except Exception as exc:
            logger.error("PlatformAgent: failed to connect %s: %s", name, exc)
            await self._judge.release_task(self.AGENT_ID, f"platform:{name}")
            return False, "CONNECT_FAILED:" + type(exc).__name__

    async def disconnect_platform(self, name: str) -> tuple[bool, str]:
        """Disconnect one platform and release its Judge resource lock."""
        connector = self._connectors.pop(name, None)
        task = self._tasks.pop(name, None)
        if connector is None:
            return False, "PLATFORM_NOT_CONNECTED"
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        try:
            await connector.disconnect()
        except Exception as exc:
            logger.warning("PlatformAgent: error disconnecting %s: %s", name, exc)
            return False, "DISCONNECT_FAILED:" + type(exc).__name__
        finally:
            await self._judge.release_task(self.AGENT_ID, f"platform:{name}")
        return True, "DISCONNECTED"

    async def stop(self) -> None:
        """Disconnect all active platforms during an orderly shutdown."""
        for name in list(self._connectors):
            await self.disconnect_platform(name)
        logger.info("PlatformAgent: all platforms disconnected")

    async def send_to(
        self, platform: str, text: str, channel: Optional[str] = None
    ) -> tuple[bool, str]:
        """Send to an already connected platform under Judge supervision."""
        connector = self._connectors.get(platform)
        if connector is None:
            return False, "PLATFORM_NOT_CONNECTED"
        task = {"resource": f"platform:{platform}", "action": "send"}
        approved, reason = await self._judge.approve_task(self.AGENT_ID, task)
        if not approved:
            return False, f"JUDGE_DENIED:{reason}"
        try:
            await connector.send_message(text, channel)
            return True, "SENT"
        except Exception as exc:
            logger.error("PlatformAgent: send failed for %s: %s", platform, exc)
            return False, "SEND_FAILED:" + type(exc).__name__
        finally:
            await self._judge.release_task(self.AGENT_ID, f"platform:{platform}")

    async def _listen(
        self, name: str, connector: PlatformConnector
    ) -> None:
        """Read messages from *connector* and log/dispatch them."""
        try:
            async for message in connector.read_chat():
                logger.info(
                    "[%s] %s: %s",
                    name,
                    message.get("user"),
                    message.get("text"),
                )
                # Future: forward to event bus
                # await send_event("chat_processor", message)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            logger.error("PlatformAgent listener %s crashed: %s", name, exc)
