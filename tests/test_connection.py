"""Offline checks for the official Bot API WebSocket client.

A small local WebSocket server imitates the Highrise Bot API: handshake,
SessionMetadata, ChatRequest/ChatResponse, chat/tip/join/leave events,
keepalive, a dropped connection, a fatal stop, and room moves. No token or
internet is needed.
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
import highrise_api as api_module  # noqa: E402
from bot import BotAPI, FatalBotError, RoomBot, RoomEntry, load_config  # noqa: E402


def metadata(room_name: str) -> dict:
    return {
        "_type": "SessionMetadata",
        "user_id": "bot1",
        "room_info": {"owner_id": "owner", "room_name": room_name},
        "rate_limits": {},
        "connection_id": "conn-test",
    }


def chat_event(user_id: str, username: str, message: str, whisper: bool = False) -> dict:
    return {
        "_type": "ChatEvent",
        "user": {"id": user_id, "username": username},
        "message": message,
        "whisper": whisper,
    }


def join_event(user_id: str, username: str) -> dict:
    return {
        "_type": "UserJoinedEvent",
        "user": {"id": user_id, "username": username},
        "position": {"x": 1, "y": 2},
    }


def leave_event(user_id: str, username: str) -> dict:
    return {
        "_type": "UserLeftEvent",
        "user": {"id": user_id, "username": username},
    }


class ConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._saved = (
            bot_module.CHAT_MIN_INTERVAL,
            api_module.KEEPALIVE_INTERVAL,
            api_module.RECONNECT_BASE_SECONDS,
            api_module.RECONNECT_MAX_SECONDS,
        )
        bot_module.CHAT_MIN_INTERVAL = 0.0
        api_module.KEEPALIVE_INTERVAL = 0.2
        api_module.RECONNECT_BASE_SECONDS = 0.1
        api_module.RECONNECT_MAX_SECONDS = 0.2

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
            api_module.KEEPALIVE_INTERVAL,
            api_module.RECONNECT_BASE_SECONDS,
            api_module.RECONNECT_MAX_SECONDS,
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

    async def test_joins_takes_commands_and_reconnects_after_drop(self) -> None:
        connections = 0
        headers_seen: list[dict] = []
        chats: list[tuple[int, str]] = []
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
                await ws.send_json(chat_event("alice", "Alice", "!rules"))
                # A whispered command is not public chat and must be ignored.
                await ws.send_json(chat_event("alice", "Alice", "!rules", whisper=True))
            else:
                await ws.send_json(chat_event("bob", "Bob", "!hi"))
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                data = json.loads(msg.data)
                ftype = data.get("_type")
                if ftype == "KeepaliveRequest":
                    await ws.send_json({"_type": "KeepaliveResponse", "rid": data.get("rid")})
                    continue
                if ftype == "ChatRequest":
                    await ws.send_json({"_type": "ChatResponse", "rid": data.get("rid")})
                    chats.append((conn, data.get("message", "")))
                    if conn == 1 and "DJ da Bot room rules:" in data.get("message", ""):
                        # Drop the link right after the first public reply.
                        await ws.close()
                        break
                    if conn == 2 and "Hey Bob!" in data.get("message", ""):
                        second_done.set()
                else:
                    await ws.send_json({"_type": "Error", "rid": data.get("rid"), "message": "unknown"})
            return ws

        await self.start_server(handler)
        bot = RoomBot(load_config(ROOT / "config.json"))
        api = BotAPI("room123", "token-abc", bot, url=self.url)
        bot.api = api
        self.task = asyncio.create_task(api.run())

        await asyncio.wait_for(second_done.wait(), timeout=10)
        self.assertGreaterEqual(connections, 2)
        self.assertEqual(headers_seen[0]["room-id"], "room123")
        self.assertEqual(headers_seen[0]["api-token"], "token-abc")
        self.assertEqual(
            headers_seen[0]["events"], "chat,tip_reaction,user_joined,user_left"
        )
        messages = [text for _, text in chats]
        rules_replies = [m for m in messages if "DJ da Bot room rules:" in m]
        self.assertEqual(len(rules_replies), 1)
        self.assertTrue(any("Hey Bob!" in m for m in messages))

    async def test_keepalive_is_sent(self) -> None:
        keepalives = 0
        done = asyncio.Event()

        async def handler(request: web.Request) -> web.WebSocketResponse:
            nonlocal keepalives
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            await ws.send_json(metadata("Test Room"))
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
            await ws.send_json(metadata("Test Room"))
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
            await ws.send_json(metadata("Test Room"))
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

    async def test_join_and_leave_events_make_welcome_and_goodbye(self) -> None:
        chats: list[str] = []
        done = asyncio.Event()

        async def handler(request: web.Request) -> web.WebSocketResponse:
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            await ws.send_json(metadata("Test Room"))
            # A new person joins.
            await ws.send_json(join_event("newbie", "NewGuy"))
            # The bot's own join event must not be greeted.
            await ws.send_json(join_event("bot1", "StickzDJBot"))
            # An event with missing user data must not crash the bot.
            await ws.send_json({"_type": "UserJoinedEvent"})
            await ws.send_json({"_type": "UserLeftEvent", "user": None})
            await ws.send_json(leave_event("newbie", "NewGuy"))
            await ws.send_json(join_event("second", "SecondGuy"))
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                data = json.loads(msg.data)
                ftype = data.get("_type")
                if ftype == "KeepaliveRequest":
                    await ws.send_json({"_type": "KeepaliveResponse"})
                elif ftype == "ChatRequest":
                    await ws.send_json({"_type": "ChatResponse", "rid": data.get("rid")})
                    chats.append(data.get("message", ""))
                    joined = " || ".join(chats)
                    if (
                        "Welcome to the room, NewGuy! I am DJ da Bot." in joined
                        and "Bye NewGuy! DJ da Bot says thanks for stopping by!" in joined
                        and "Welcome to the room, SecondGuy! I am DJ da Bot." in joined
                    ):
                        done.set()
            return ws

        await self.start_server(handler)
        bot = RoomBot(load_config(ROOT / "config.json"))
        api = BotAPI("room123", "token-abc", bot, url=self.url)
        bot.api = api
        self.task = asyncio.create_task(api.run())
        await asyncio.wait_for(done.wait(), timeout=10)
        joined = " || ".join(chats)
        self.assertEqual(joined.count("NewGuy"), 2)
        self.assertNotIn("StickzDJBot", joined)
        self.assertFalse(self.task.done())

    def move_config(self):
        cfg = load_config(ROOT / "config.json")
        cfg.rooms = [
            RoomEntry(name="Old Room", room_id="room-old"),
            RoomEntry(name="Main Room", room_id="room-main"),
        ]
        return cfg

    async def test_move_to_another_room_reconnects_and_announces(self) -> None:
        connections: list[str] = []
        new_chats: list[str] = []
        arrived = asyncio.Event()

        async def handler(request: web.Request) -> web.WebSocketResponse:
            room_header = request.headers.get("room-id") or ""
            connections.append(room_header)
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            if room_header == "room-old":
                await ws.send_json(metadata("Old Room"))
                await ws.send_json(
                    chat_event("owner", "OwnerMark", "Aye DJ! Main Room")
                )
            elif room_header == "room-main":
                await ws.send_json(metadata("Main Room"))
            else:
                await ws.send_json(metadata("Unexpected Room"))
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                data = json.loads(msg.data)
                ftype = data.get("_type")
                if ftype == "KeepaliveRequest":
                    await ws.send_json({"_type": "KeepaliveResponse"})
                elif ftype == "ChatRequest":
                    await ws.send_json({"_type": "ChatResponse", "rid": data.get("rid")})
                    text = data.get("message", "")
                    if room_header == "room-main":
                        new_chats.append(text)
                        if "DJ da Bot is here in Main Room" in text:
                            arrived.set()
            return ws

        await self.start_server(handler)
        bot = RoomBot(self.move_config())
        api = BotAPI("room-old", "token-abc", bot, url=self.url)
        bot.api = api
        self.task = asyncio.create_task(api.run())

        await asyncio.wait_for(arrived.wait(), timeout=10)
        self.assertTrue(
            any(
                "Aye! DJ da Bot is here in Main Room! Type !help to see my commands." in m
                for m in new_chats
            )
        )
        self.assertEqual(api.room_id, "room-main")
        self.assertEqual(api.room_name, "Main Room")
        self.assertEqual(connections, ["room-old", "room-main"])

    async def test_failed_move_returns_to_old_room_and_explains(self) -> None:
        old_connections = 0
        old_chats: list[str] = []
        explained = asyncio.Event()

        async def handler(request: web.Request) -> web.StreamResponse:
            nonlocal old_connections
            room_header = request.headers.get("room-id") or ""
            if room_header == "room-main":
                # No designer rights in the target room.
                return web.Response(status=403, text="forbidden")
            old_connections += 1
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            await ws.send_json(metadata("Old Room"))
            if old_connections == 1:
                await ws.send_json(
                    chat_event("owner", "OwnerMark", "Aye DJ! Main Room")
                )
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                data = json.loads(msg.data)
                ftype = data.get("_type")
                if ftype == "KeepaliveRequest":
                    await ws.send_json({"_type": "KeepaliveResponse"})
                elif ftype == "ChatRequest":
                    await ws.send_json({"_type": "ChatResponse", "rid": data.get("rid")})
                    text = data.get("message", "")
                    old_chats.append(text)
                    if "DJ da Bot could not move to Main Room." in text:
                        explained.set()
            return ws

        await self.start_server(handler)
        bot = RoomBot(self.move_config())
        api = BotAPI("room-old", "token-abc", bot, url=self.url)
        bot.api = api
        self.task = asyncio.create_task(api.run())

        await asyncio.wait_for(explained.wait(), timeout=10)
        self.assertGreaterEqual(old_connections, 2)
        self.assertEqual(api.room_id, "room-old")
        self.assertEqual(api.room_name, "Old Room")
        self.assertTrue(api.connected)
        self.assertFalse(self.task.done())
        joined = " || ".join(old_chats)
        self.assertIn("designer rights", joined)
        self.assertIn("I stayed here.", joined)
        # The bot still answers in the old room after the failed move.
        old_chats.clear()
        old_connections_before = old_connections
        await bot.on_chat(bot_module.User(id="alice", username="Alice"), "!rules")
        self.assertIn("DJ da Bot room rules:", " || ".join(old_chats))
        self.assertEqual(old_connections, old_connections_before)


if __name__ == "__main__":
    unittest.main()
