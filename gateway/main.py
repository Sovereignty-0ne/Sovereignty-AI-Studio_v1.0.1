"""Gateway orchestrator — instantiates all agents and runs the async pipeline.

The gateway is the single entry point for the multi-agent system.  It:
1. Creates a shared JudgeAgent
2. Creates and wires all specialist agents (AI Router, Plugin, Platform, Voice)
3. Starts the event bus processing loop
4. Verifies signed owner-session capabilities at the HTTP boundary
5. Exposes a minimal HTTP API (GATEWAY_PORT, default 9001) for authorized control
"""

import asyncio
import json
import logging
import os
from typing import Any, Dict

from aiohttp import web  # type: ignore

from agents.judge_agent.judge import JudgeAgent
from agents.ai_router_agent.router import AIRouterAgent
from agents.plugin_agent.plugin_manager import PluginAgent
from agents.platform_agent.platform_manager import PlatformAgent
from agents.voice_assist_agent.voice_manager import VoiceAssistAgent
from event_bus import bus as event_bus
from backend.coordination.session_authorization import (
    SessionAuthorizationError,
    verify_session_proof,
)

logger = logging.getLogger(__name__)

_GATEWAY_PORT = int(os.getenv("GATEWAY_PORT", "9001"))


# ---------------------------------------------------------------------------
# HTTP handlers
# ---------------------------------------------------------------------------

_ROUTE_CAPABILITIES = {
    "/api/chat": "ai.inference",
    "/api/voice": "voice.command",
    "/api/judge/log": "judge.read",
}


@web.middleware
async def owner_session_middleware(request: web.Request, handler):
    """Re-verify the signed owner session inside the gateway, not only at ingress."""
    capability = _ROUTE_CAPABILITIES.get(request.path)
    if capability is None and request.path.startswith("/api/plugins/") and request.path.endswith("/run"):
        capability = "plugin.execute"
    if capability is None and request.path.startswith("/api/platforms/"):
        if request.path.endswith("/connect"):
            capability = "platform.connect"
        elif request.path.endswith("/disconnect"):
            capability = "platform.disconnect"
        elif request.path.endswith("/send"):
            capability = "platform.send"
    if capability is None:
        return await handler(request)

    owner_id = os.getenv("SOVEREIGN_OWNER_ID", "")
    signing_key = os.getenv("SOVEREIGN_SESSION_SIGNING_KEY", "")
    if not owner_id or len(signing_key.encode("utf-8")) < 32:
        return web.json_response({
            "status": "UNAVAILABLE",
            "code": "OWNER_SESSION_VERIFIER_NOT_CONFIGURED",
            "capability": capability,
        }, status=503)

    proof = request.headers.get("X-Sovereignty-Owner-Session", "")
    try:
        session = verify_session_proof(proof, secret=signing_key.encode("utf-8"))
    except SessionAuthorizationError as exc:
        return web.json_response({
            "status": "DENY",
            "code": "OWNER_SESSION_INVALID",
            "reason": str(exc),
            "capability": capability,
        }, status=401)

    if session.identity_id != owner_id:
        return web.json_response({
            "status": "DENY",
            "code": "OWNER_IDENTITY_MISMATCH",
            "capability": capability,
        }, status=403)
    if not session.allows(capability):
        return web.json_response({
            "status": "DENY",
            "code": "OWNER_CAPABILITY_MISSING",
            "capability": capability,
        }, status=403)

    request["owner_session"] = session
    return await handler(request)


async def health_handler(request: web.Request) -> web.Response:
    return web.json_response({"status": "ok", "service": "sovereignty-gateway"})


async def ready_handler(request: web.Request) -> web.Response:
    """Readiness requires real provider configuration and owner-bound governance."""
    router: AIRouterAgent = request.app["ai_router"]
    ready = router.ready
    return web.json_response(
        {
            "status": "ready" if ready else "not_ready",
            "service": "sovereignty-gateway",
            "providers": router._router.available_providers,
            "governance_ready": bool(getattr(router._router, "governance_ready", False)),
        },
        status=200 if ready else 503,
    )


async def chat_handler(request: web.Request) -> web.Response:
    """Route an AI chat request through the AI Router Agent."""
    router: AIRouterAgent = request.app["ai_router"]
    try:
        body: Dict[str, Any] = await request.json()
    except Exception:
        raise web.HTTPBadRequest(reason="Invalid JSON body")

    success, result = await router.route(body)
    if success:
        return web.json_response({"ok": True, "result": result})
    return web.json_response({"ok": False, "error": result}, status=502)


async def voice_handler(request: web.Request) -> web.Response:
    """Handle a voice command through the Voice Assist Agent."""
    agent: VoiceAssistAgent = request.app["voice_assist"]
    try:
        body: Dict[str, Any] = await request.json()
    except Exception:
        raise web.HTTPBadRequest(reason="Invalid JSON body")

    response = await agent.handle_command(body)
    return web.json_response(response)


async def plugin_run_handler(request: web.Request) -> web.Response:
    """Run a plugin by ID."""
    plugin_agent: PluginAgent = request.app["plugin_agent"]
    plugin_id = request.match_info.get("plugin_id", "")
    try:
        body: Dict[str, Any] = await request.json()
    except Exception:
        body = {}

    success, result = await plugin_agent.run_plugin(plugin_id, body)
    if success:
        return web.json_response({"ok": True, "result": result})
    return web.json_response({"ok": False, "error": str(result)}, status=500)


async def judge_log_handler(request: web.Request) -> web.Response:
    """Return the Judge task log."""
    judge: JudgeAgent = request.app["judge"]
    return web.json_response({"log": judge.get_task_log()})


async def platform_connect_handler(request: web.Request) -> web.Response:
    """Connect one streaming platform after a signed platform.connect capability."""
    agent: PlatformAgent = request.app["platform_agent"]
    platform = request.match_info.get("platform", "")
    ok, result = await agent.connect_platform(platform)
    return web.json_response({"ok": ok, "platform": platform, "result": result}, status=200 if ok else 409)


async def platform_disconnect_handler(request: web.Request) -> web.Response:
    """Disconnect one platform after a signed platform.disconnect capability."""
    agent: PlatformAgent = request.app["platform_agent"]
    platform = request.match_info.get("platform", "")
    ok, result = await agent.disconnect_platform(platform)
    return web.json_response({"ok": ok, "platform": platform, "result": result}, status=200 if ok else 409)


async def platform_send_handler(request: web.Request) -> web.Response:
    """Send an explicitly supplied message to a connected platform."""
    agent: PlatformAgent = request.app["platform_agent"]
    platform = request.match_info.get("platform", "")
    try:
        body: Dict[str, Any] = await request.json()
    except Exception:
        raise web.HTTPBadRequest(reason="Invalid JSON body")
    message = body.get("text")
    if not isinstance(message, str) or not message.strip():
        raise web.HTTPBadRequest(reason="A non-empty text field is required")
    channel = body.get("channel")
    if channel is not None and not isinstance(channel, str):
        raise web.HTTPBadRequest(reason="channel must be a string")
    ok, result = await agent.send_to(platform, message, channel)
    return web.json_response({"ok": ok, "platform": platform, "result": result}, status=200 if ok else 409)


# ---------------------------------------------------------------------------
# Event bus handlers
# ---------------------------------------------------------------------------

async def _handle_ai_task(task: Dict[str, Any]) -> None:
    router: AIRouterAgent = _app["ai_router"]
    success, result = await router.route(task)
    logger.info("Event bus AI task: success=%s", success)


async def _handle_voice_task(task: Dict[str, Any]) -> None:
    agent: VoiceAssistAgent = _app["voice_assist"]
    await agent.handle_command(task)


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------

_app: web.Application = web.Application()


def _create_app(judge: JudgeAgent) -> web.Application:
    app = web.Application(middlewares=[owner_session_middleware])

    # Shared agents
    ai_router = AIRouterAgent(judge)
    plugin_agent = PluginAgent(judge)
    platform_agent = PlatformAgent(judge)
    voice_assist = VoiceAssistAgent(judge)

    app["judge"] = judge
    app["ai_router"] = ai_router
    app["plugin_agent"] = plugin_agent
    app["platform_agent"] = platform_agent
    app["voice_assist"] = voice_assist

    # Routes
    app.router.add_get("/health", health_handler)
    app.router.add_get("/ready", ready_handler)
    app.router.add_post("/api/chat", chat_handler)
    app.router.add_post("/api/voice", voice_handler)
    app.router.add_post("/api/plugins/{plugin_id}/run", plugin_run_handler)
    app.router.add_get("/api/judge/log", judge_log_handler)
    app.router.add_post("/api/platforms/{platform}/connect", platform_connect_handler)
    app.router.add_post("/api/platforms/{platform}/disconnect", platform_disconnect_handler)
    app.router.add_post("/api/platforms/{platform}/send", platform_send_handler)

    return app


# ---------------------------------------------------------------------------
# Example task pipeline
# ---------------------------------------------------------------------------

async def _example_pipeline(
    judge: JudgeAgent,
    ai_router: AIRouterAgent,
    plugin_agent: PluginAgent,
    voice_assist: VoiceAssistAgent,
) -> None:
    """Demonstrate all agents cooperating through the Judge."""
    logger.info("=== Running example pipeline ===")

    # 1. Voice wizard — walk through all wizard steps
    from agents.voice_assist_agent.voice_manager import _WIZARD_STEPS
    for _ in range(len(_WIZARD_STEPS)):
        resp = await voice_assist.handle_command({"command": "wizard_step", "payload": {}})
        logger.info("Voice wizard: %s", resp["text"])

    # 2. Plugin discovery
    discovered = plugin_agent.discover()
    logger.info("Discovered plugins: %s", discovered)

    # 3. Provider calls are never triggered by startup examples. Every live
    # inference request must arrive with a task-bound Gate proof.
    logger.info("Provider dispatch waits for an owner-authorized request.")

    logger.info("=== Pipeline complete ===")


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s — %(message)s",
    )

    judge = JudgeAgent()
    judge.start_metrics()

    global _app
    _app = _create_app(judge)

    # Register event bus handlers
    event_bus.register_handler("ai_router", _handle_ai_task)
    event_bus.register_handler("voice_assist", _handle_voice_task)

    # Discover plugins
    plugin_agent: PluginAgent = _app["plugin_agent"]
    plugin_agent.discover()

    # External platforms remain idle until an authenticated owner calls the explicit connect route.
    platform_agent: PlatformAgent = _app["platform_agent"]

    # Start event bus in background
    bus_task = asyncio.create_task(event_bus.process_events(), name="event-bus")

    # Start HTTP server
    runner = web.AppRunner(_app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", _GATEWAY_PORT)
    await site.start()
    logger.info("Gateway running on port %d", _GATEWAY_PORT)

    try:
        await asyncio.Event().wait()  # run forever
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        bus_task.cancel()
        await platform_agent.stop()
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
