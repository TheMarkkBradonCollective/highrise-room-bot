"""Offline checks for the official Bot API WebSocket client.

A small local WebSocket server imitates the Highrise Bot API: handshake,
SessionMetadata, ChatRequest/ChatResponse, events, keepalive, a dropped
connection, and a fatal stop. No token or internet is needed.
Run from the repo root:  python -m unittest discover -s tests -v
"""

from __future__ import annotations

import asyncio
import json
import sys
import unittest
from pathlib import Path

from aiohttp import WSMsgType, web

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import bot as bot_module  # noqa: E402
from bot import BotAPI, FatalBotError, RoomBot, load_config  # noqa: E402


class ConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._saved = (
            bot_module.CHAT_MIN_INTERVAL,
            bot_module.KEEPALIVE_INTERVAL,
            bot_module.RECONNECT_BASE_SECONDS,
            bot_module.RECONNECT_MAX_SECONDS,
        )
        bot_module.CHAT_MIN_INTERVAL = 0.0
        bot_module.KEEPALIVE_INTERVAL = 0.2
        bot_module.RECONNECT_BASE_SECONDS = 0.1
        bot_module.RECONNECT_MAX_SECONDS = 0.2

        self.runner: web.AppRunner | None = None
        self.task: asyncio.Task | None = None
        self.url = ""

    async def asyncTearDown(self) -> None:
        if self.task is not None:
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, FatalBotError):
                pass
        if self.runner is not None:
            await self.runner.cleanup()
        (
            bot_module.CHAT_MIN_INTERVAL,
            bot_module.KEEPALIVE_INTERVAL,
            bot_module.RECONNECT_BASE_SECONDS,
            bot_module.RECONNECT_MAX_SECONDS,
        ) = self._saved

    async def start_server(self, handler) -> None:
        app = web.Application()
        app.router.add_get("/ws", handler)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        port = self.runner.addresses[0][1]
        self.url = f"ws://127.0.0.1:{port}/ws"

    async def test_joins_takes_requests_and_reconnects_after_drop(self) -> None:
        connections = 0
        requests_seen: list[tuple[int, dict]] = []
        headers_seen: list[dict] = []
        second_done = asyncio.Event()

        async def handler(request: web.Request) -> web.WebSocketResponse:
            nonlocal connections
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            connections += 1
            conn = connections
            headers_seen.append(
                {
                    "room-id": request.headers.get("room-id"),
                    "api-token": request.headers.get("api-token"),
                    "events": request.query.get("events"),
                }
            )
            await ws.send_json(
                {
                    "_type": "SessionMetadata",
                    "user_id": "bot1",
                    "room_info": {"owner_id": "owner", "room_name": "Test Room"},
                    "rate_limits": {"chat": [10, 1.0]},
                    "connection_id": f"conn-{conn}",
                }
            )
            if conn == 1:
                await ws.send_json(
                    {
                        "_type": "ChatEvent",
                        "user": {"id": "alice", "username": "Alice"},
                        "message": "!request Song A",
                        "whisper": False,
                    }
                )
                # A whisper must be ignored by the bot.
                await ws.send_json(
                    {
                        "_type": "ChatEvent",
                        "user": {"id": "alice", "username": "Alice"},
                        "message": "!request Whispered Song",
                        "whisper": True,
                    }
                )
            else:
                await ws.send_json(
                    {
                        "_type": "ChatEvent",
                        "user": {"id": "bob", "username": "Bob"},
                        "message": "!queue",
                        "whisper": False,
                    }
                )
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                data = json.loads(msg.data)
                ftype = data.get("_type")
                if ftype == "KeepaliveRequest":
                    await ws.send_json({"_type": "KeepaliveResponse", "rid": data.get("rid")})
                    continue
                requests_seen.append((conn, data))
                if ftype == "ChatRequest":
                    await ws.send_json({"_type": "ChatResponse", "rid": data.get("rid")})
                    if "Added to the queue" in data.get("message", ""):
                        # Drop the link right after the first public reply.
                        await ws.close()
                        break
                    if "Up next (1):" in data.get("message", ""):
                        second_done.set()
                else:
                    await ws.send_json({"_type": "Error", "rid": data.get("rid"), "message": "unknown"})
            return ws

        await self.start_server(handler)
        cfg = load_config(ROOT / "config.json")
        bot = RoomBot(cfg)
        api = BotAPI("room123", "token-abc", bot, url=self.url)
        bot.api = api
        self.task = asyncio.create_task(api.run())

        await asyncio.wait_for(second_done.wait(), timeout=10)
        self.assertGreaterEqual(connections, 2)
        self.assertEqual(headers_seen[0]["room-id"], "room123")
        self.assertEqual(headers_seen[0]["api-token"], "token-abc")
        self.assertEqual(headers_seen[0]["events"], "chat,tip_reaction")

        # State and queue survive the reconnect.
        self.assertEqual([item.song for item in bot.queue], ["Song A"])
        sent_chats = [
            data
            for _, data in requests_seen
            if data.get("_type") == "ChatRequest"
        ]
        messages = [data["message"] for data in sent_chats]
        self.assertTrue(any("Added to the queue (#1): Song A" in m for m in messages))
        self.assertTrue(any("Up next (1):" in m for m in messages))
        self.assertTrue(any("1. Song A (@Alice)" in m for m in messages))
        self.assertTrue(all(data.get("whisper_target_id") is None for data in sent_chats))
        self.assertNotIn("Whispered Song", " ".join(messages))

    async def test_keepalive_is_sent(self) -> None:
        keepalives = 0
        done = asyncio.Event()

        async def handler(request: web.Request) -> web.WebSocketResponse:
            nonlocal keepalives
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            await ws.send_json(
                {
                    "_type": "SessionMetadata",
                    "user_id": "bot1",
                    "room_info": {"owner_id": "owner", "room_name": "Test Room"},
                    "rate_limits": {},
                    "connection_id": "conn-1",
                }
            )
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    data = json.loads(msg.data)
                    if data.get("_type") == "KeepaliveRequest":
                        keepalives += 1
                        await ws.send_json({"_type": "KeepaliveResponse"})
                        if keepalives >= 2:
                            done.set()
            return ws

        await self.start_server(handler)
        bot = RoomBot(load_config(ROOT / "config.json"))
        api = BotAPI("room123", "token-abc", bot, url=self.url)
        bot.api = api
        self.task = asyncio.create_task(api.run())
        await asyncio.wait_for(done.wait(), timeout=5)
        self.assertGreaterEqual(keepalives, 2)

    async def test_handshake_failure_retries(self) -> None:
        attempts = 0
        done = asyncio.Event()

        async def handler(request: web.Request) -> web.StreamResponse:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                return web.Response(status=500, text="try later")
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            done.set()
            await ws.send_json(
                {
                    "_type": "SessionMetadata",
                    "user_id": "bot1",
                    "room_info": {"owner_id": "owner", "room_name": "Test Room"},
                    "rate_limits": {},
                    "connection_id": "conn-2",
                }
            )
            async for _ in ws:
                pass
            return ws

        await self.start_server(handler)
        bot = RoomBot(load_config(ROOT / "config.json"))
        api = BotAPI("room123", "token-abc", bot, url=self.url)
        bot.api = api
        self.task = asyncio.create_task(api.run())
        await asyncio.wait_for(done.wait(), timeout=5)
        self.assertGreaterEqual(attempts, 2)

    async def test_fatal_error_stops_the_bot(self) -> None:
        async def handler(request: web.Request) -> web.WebSocketResponse:
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            await ws.send_json(
                {
                    "_type": "Error",
                    "message": "invalid token",
                    "do_not_reconnect": True,
                }
            )
            await ws.close()
            return ws

        await self.start_server(handler)
        bot = RoomBot(load_config(ROOT / "config.json"))
        api = BotAPI("room123", "bad-token", bot, url=self.url)
        bot.api = api
        self.task = asyncio.create_task(api.run())
        with self.assertRaises(FatalBotError) as ctx:
            await asyncio.wait_for(self.task, timeout=5)
        self.assertIn("invalid token", str(ctx.exception))

    async def test_tip_event_reaches_bot(self) -> None:
        done = asyncio.Event()

        async def handler(request: web.Request) -> web.WebSocketResponse:
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            await ws.send_json(
                {
                    "_type": "SessionMetadata",
                    "user_id": "bot1",
                    "room_info": {"owner_id": "owner", "room_name": "Test Room"},
                    "rate_limits": {},
                    "connection_id": "conn-1",
                }
            )
            await ws.send_json(
                {
                    "_type": "TipReactionEvent",
                    "sender": {"id": "alice", "username": "Alice"},
                    "receiver": {"id": "bot1", "username": "RoomBot"},
                    "item": {"type": "gold", "amount": 3},
                }
            )
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                data = json.loads(msg.data)
                if data.get("_type") == "ReactionRequest":
                    await ws.send_json({"_type": "ReactionResponse", "rid": data.get("rid")})
                    self.assertEqual(data.get("reaction"), "heart")
                    self.assertEqual(data.get("target_user_id"), "alice")
                elif data.get("_type") == "ChatRequest":
                    await ws.send_json({"_type": "ChatResponse", "rid": data.get("rid")})
                    if "Thank you @Alice for the 3 gold" in data.get("message", ""):
                        done.set()
            return ws

        await self.start_server(handler)
        bot = RoomBot(load_config(ROOT / "config.json"))
        api = BotAPI("room123", "token-abc", bot, url=self.url)
        bot.api = api
        self.task = asyncio.create_task(api.run())
        await asyncio.wait_for(done.wait(), timeout=5)


if __name__ == "__main__":
    unittest.main()
