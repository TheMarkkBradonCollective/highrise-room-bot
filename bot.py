"""Room bot for Markk's Highrise room.

Talks to the official Highrise Bot API over a WebSocket (the same protocol as
the official Python SDK) and joins the room as the bot's own avatar. The bot
keeps the connection alive, reconnects by itself when the link drops, and
listens only for chat and tip events.

What the bot can do: chat announcements, song request queue, vote skip,
shoutouts, tip/thanks reactions, staff moderation (mute, kick, ban), and room
hopping to the rooms listed in config.json.

What the bot cannot do: the official Bot API has no music playback or audio
control. The bot never plays or skips real music. A human DJ plays the songs
and uses the room music player. The bot only keeps the list and announces.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import math
import os
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

import aiohttp
from dotenv import load_dotenv

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("roombot")

CONFIG_PATH = Path(__file__).with_name("config.json")
ENV_PATH = Path(__file__).with_name(".env")

# Official Bot API endpoint and protocol limits.
DEFAULT_API_URL = "wss://highrise.game/web/botapi"
USER_AGENT = "highrise-room-bot/1.0 (official Highrise Bot API)"
SUBSCRIBED_EVENTS = "chat,tip_reaction"
KEEPALIVE_INTERVAL = 10.0  # API requires a keepalive every 15 seconds
FIRST_FRAME_TIMEOUT = 20.0
READ_TIMEOUT = 30.0
REQUEST_TIMEOUT = 10.0
MOVE_TIMEOUT = 30.0

# Reconnect pacing (seconds).
RECONNECT_BASE_SECONDS = 2.0
RECONNECT_MAX_SECONDS = 30.0
STABLE_CONNECTION_SECONDS = 60.0

# API docs: keep outgoing requests at about 1 per second or slower.
CHAT_MIN_INTERVAL = 1.1
MAX_CHAT_CHARS = 200
MAX_SONG_CHARS = 80
MAX_REASON_CHARS = 80
DEFAULT_MUTE_MINUTES = 10
MAX_MUTE_MINUTES = 1440
API_TIMEOUT = 5.0
PRIVILEGE_CACHE_SECONDS = 60.0

# Internal command keys, in help order.
PUBLIC_COMMANDS = [
    "help",
    "queue",
    "request",
    "next",
    "voteskip",
    "tip",
    "thanks",
    "rules",
]
STAFF_COMMANDS = [
    "nowplaying",
    "skip",
    "remove",
    "clearqueue",
    "move",
    "shoutout",
    "mute",
    "kick",
    "ban",
]
ALL_COMMANDS = PUBLIC_COMMANDS + STAFF_COMMANDS

COMMAND_HELP = {
    "help": "show commands",
    "queue": "show now playing and what is next",
    "request": "<song> add a song request",
    "next": "show the next song",
    "voteskip": "vote to skip the current song",
    "tip": "<@user> [reason] send a tip cheer",
    "thanks": "<@user> [reason] say thanks",
    "rules": "show room rules",
    "nowplaying": "<song> set now playing (staff)",
    "skip": "finish this song and start the next one (staff)",
    "remove": "<number> remove a queued song (staff)",
    "clearqueue": "empty the queue (staff)",
    "move": "move me to another of Markk's rooms (staff, no prefix)",
    "shoutout": "<message> send a room shoutout (staff)",
    "mute": "<@user> [minutes] mute a user (staff)",
    "kick": "<@user> kick a user (staff)",
    "ban": "<@user> ban a user (staff)",
}


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Command:
    key: str
    name: str
    enabled: bool


@dataclass(frozen=True)
class RoomEntry:
    name: str
    room_id: str


@dataclass
class Config:
    prefix: str = "!"
    bot_name: str = "DJ"
    designers: set[str] = field(default_factory=set)
    rules: str = "Be kind. No spam. No hate. Have fun."
    queue_limit: int = 25
    shoutout_cooldown: float = 30.0
    tip_cooldown: float = 15.0
    vote_min_votes: int = 2
    vote_percent: int = 50
    vote_window: int = 90
    move_cooldown: float = 20.0
    move_guest_cooldown: float = 60.0
    rooms: list[RoomEntry] = field(default_factory=list)
    commands: dict[str, Command] = field(default_factory=dict)

    def command(self, trigger: str) -> Command | None:
        """Return the enabled command whose chat name matches the trigger."""
        wanted = trigger.strip().lower()
        for cmd in self.commands.values():
            if cmd.enabled and cmd.name.lower() == wanted:
                return cmd
        return None

    def cmd_name(self, key: str) -> str:
        cmd = self.commands.get(key)
        return cmd.name if cmd else key

    def cmd_enabled(self, key: str) -> bool:
        cmd = self.commands.get(key)
        return bool(cmd and cmd.enabled)

    def find_room(self, wanted: str) -> RoomEntry | None:
        """Find a room in the list by its name or its room ID."""
        needle = " ".join(wanted.lower().split())
        if not needle:
            return None
        compact = needle.replace(" ", "")
        for room in self.rooms:
            name = " ".join(room.name.lower().split())
            if name == needle or name.replace(" ", "") == compact:
                return room
            if room.room_id.lower() == needle:
                return room
        return None


def load_config(path: Path = CONFIG_PATH) -> Config:
    """Read config.json. Small, plain JSON that Markk can edit in any text app."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("config.json must contain one JSON object")

    prefix = raw.get("prefix", "!")
    if not isinstance(prefix, str):
        raise ValueError("'prefix' must be text, for example \"!\"")

    designers_raw = raw.get("designers", [])
    if not isinstance(designers_raw, list):
        raise ValueError("'designers' must be a list of Highrise usernames")
    designers = {
        str(name).strip().lower() for name in designers_raw if str(name).strip()
    }

    bot_name = str(raw.get("bot_name", "DJ")).strip() or "DJ"

    rooms_raw = raw.get("rooms", [])
    if not isinstance(rooms_raw, list):
        raise ValueError("'rooms' must be a list of {\"name\": ..., \"id\": ...} entries")
    rooms: list[RoomEntry] = []
    for entry in rooms_raw:
        if not isinstance(entry, dict):
            continue
        raw_id = str(entry.get("id", "") or entry.get("room_id", "")).strip()
        room_id = normalize_room_id(raw_id)
        if not room_id:
            continue
        room_name = str(entry.get("name", "")).strip() or room_id
        rooms.append(RoomEntry(name=room_name, room_id=room_id))

    commands_raw = raw.get("commands", {})
    if not isinstance(commands_raw, dict):
        raise ValueError("'commands' must be an object")

    commands: dict[str, Command] = {}
    for key in ALL_COMMANDS:
        entry = commands_raw.get(key, {})
        if isinstance(entry, bool):
            entry = {"enabled": entry}
        if not isinstance(entry, dict):
            entry = {}
        name = str(entry.get("name", key)).strip() or key
        enabled = bool(entry.get("enabled", True))
        commands[key] = Command(key=key, name=name, enabled=enabled)

    votes = raw.get("vote_skip", {})
    if not isinstance(votes, dict):
        votes = {}

    move = raw.get("move", {})
    if not isinstance(move, dict):
        move = {}

    def _number(source: dict, key: str, default, minimum, maximum=None):
        value = source.get(key, default)
        try:
            value = float(value)
        except (TypeError, ValueError):
            value = float(default)
        value = max(float(minimum), value)
        if maximum is not None:
            value = min(float(maximum), value)
        return value

    messages = raw.get("messages", {})
    if not isinstance(messages, dict):
        messages = {}

    return Config(
        prefix=prefix,
        bot_name=bot_name,
        designers=designers,
        rules=str(messages.get("rules", "Be kind. No spam. No hate. Have fun.")),
        queue_limit=int(_number(raw, "queue_limit", 25, 1, 200)),
        shoutout_cooldown=_number(raw, "shoutout_cooldown_seconds", 30, 0, 3600),
        tip_cooldown=_number(raw, "tip_cooldown_seconds", 15, 0, 3600),
        vote_min_votes=int(_number(votes, "min_votes", 2, 1, 100)),
        vote_percent=int(_number(votes, "percent", 50, 1, 100)),
        vote_window=int(_number(votes, "window_seconds", 90, 10, 600)),
        move_cooldown=_number(move, "cooldown_seconds", 20, 0, 3600),
        move_guest_cooldown=_number(move, "guest_reply_cooldown_seconds", 60, 0, 3600),
        rooms=rooms,
        commands=commands,
    )


# --------------------------------------------------------------------------
# Highrise Bot API client (raw WebSocket, official protocol)
# --------------------------------------------------------------------------


class FatalBotError(Exception):
    """Highrise told the bot to stop. Do not reconnect."""


class ResponseError(Exception):
    """Highrise answered a request with an error."""


class NotConnected(Exception):
    """The bot is between connections right now."""


@dataclass(frozen=True)
class User:
    id: str
    username: str


def _parse_user(raw: Any) -> User | None:
    if not isinstance(raw, dict):
        return None
    user_id = raw.get("id")
    username = raw.get("username")
    if not user_id or not isinstance(username, str):
        return None
    return User(id=str(user_id), username=username)


@dataclass
class MoveResult:
    ok: bool
    reason: str = ""


@dataclass
class _Move:
    old_room_id: str
    target_room_id: str
    future: "asyncio.Future[MoveResult]"
    failure: str | None = None


class BotAPI:
    """Official Highrise Bot API WebSocket client with auto-reconnect.

    The server sends one SessionMetadata frame after the handshake, then room
    events tagged with `_type`. Requests carry a `rid`; the matching response
    carries the same `rid`.
    """

    def __init__(
        self,
        room_id: str,
        api_token: str,
        bot: "RoomBot",
        url: str | None = None,
    ):
        self.room_id = room_id
        self.api_token = api_token
        self.bot = bot
        self.url = (url or os.environ.get("HIGHRISE_BOTAPI_URL") or DEFAULT_API_URL).strip()

        self.my_id: str | None = None
        self.owner_id: str | None = None
        self.room_name: str | None = None
        self.rate_limits: dict[str, Any] = {}

        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._ready = False
        self._send_lock = asyncio.Lock()
        self._chat_lock = asyncio.Lock()
        self._rid_counter = itertools.count(1)
        self._pending: dict[str, asyncio.Future[dict]] = {}
        self._handler_tasks: set[asyncio.Task] = set()
        self._fatal: FatalBotError | None = None
        self._connected_at: float = 0.0
        self._move: _Move | None = None
        self._wake = asyncio.Event()

    # ---- outgoing requests ----------------------------------------------

    @property
    def connected(self) -> bool:
        ws = self._ws
        return (
            ws is not None
            and not ws.closed
            and self._ready
            and self.my_id is not None
        )

    async def request(self, payload: dict, timeout: float = REQUEST_TIMEOUT) -> dict:
        ws = self._ws
        if ws is None or ws.closed or not self._ready or self.my_id is None:
            raise NotConnected("Not connected to Highrise right now.")
        rid = str(next(self._rid_counter))
        data = dict(payload)
        data["rid"] = rid
        fut: asyncio.Future[dict] = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        try:
            async with self._send_lock:
                await ws.send_json(data)
            resp = await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError as exc:
            raise ResponseError("Highrise did not answer in time.") from exc
        finally:
            self._pending.pop(rid, None)
        if resp.get("_type") == "Error":
            raise ResponseError(str(resp.get("message", "request failed")))
        return resp

    async def chat(self, message: str) -> None:
        await self.request(
            {
                "_type": "ChatRequest",
                "message": message,
                "whisper_target_id": None,
            }
        )

    async def send_whisper(self, user_id: str, message: str) -> None:
        await self.request(
            {
                "_type": "ChatRequest",
                "message": message,
                "whisper_target_id": user_id,
            }
        )

    async def react(self, reaction: str, target_user_id: str) -> None:
        await self.request(
            {
                "_type": "ReactionRequest",
                "reaction": reaction,
                "target_user_id": target_user_id,
            }
        )

    async def moderate_room(
        self, user_id: str, action: str, action_length: int | None = None
    ) -> None:
        payload: dict[str, Any] = {
            "_type": "ModerateRoomRequest",
            "user_id": user_id,
            "moderation_action": action,
        }
        if action_length is not None:
            payload["action_length"] = action_length
        await self.request(payload)

    async def get_room_users(self) -> list[User]:
        resp = await self.request({"_type": "GetRoomUsersRequest"})
        users: list[User] = []
        for entry in resp.get("content") or []:
            if isinstance(entry, (list, tuple)) and entry:
                candidate = _parse_user(entry[0])
            else:
                candidate = _parse_user(entry)
            if candidate is not None:
                users.append(candidate)
        return users

    async def get_room_privilege(self, user_id: str) -> dict:
        resp = await self.request(
            {"_type": "GetRoomPrivilegeRequest", "user_id": user_id}
        )
        content = resp.get("content")
        return content if isinstance(content, dict) else {}

    # ---- connection loop -------------------------------------------------

    def _ws_url(self) -> str:
        sep = "&" if "?" in self.url else "?"
        return f"{self.url}{sep}events={SUBSCRIBED_EVENTS}"

    async def run(self) -> None:
        """Connect, stay connected, and reconnect until cancelled or stopped."""
        backoff = RECONNECT_BASE_SECONDS
        async with aiohttp.ClientSession() as session:
            while True:
                room_id = self.room_id
                move = self._move
                phase = None
                if move is not None:
                    if room_id == move.target_room_id:
                        phase = "move"
                    elif room_id == move.old_room_id and move.failure is not None:
                        phase = "return"
                started = time.monotonic()
                failure_reason: str | None = None
                try:
                    await self._run_once(session, room_id)
                except FatalBotError as exc:
                    current = self._move
                    if (
                        phase == "move"
                        and current is not None
                        and current.target_room_id == room_id
                        and current.failure is None
                    ):
                        failure_reason = self._plain_reason(
                            str(exc), ("Highrise stopped the bot: ",)
                        )
                    else:
                        self._fail_move("The bot stopped.")
                        raise
                except asyncio.CancelledError:
                    self._fail_move("The bot stopped.")
                    raise
                except aiohttp.WSServerHandshakeError as exc:
                    failure_reason = self._plain_handshake_error(exc.status)
                    if phase is None:
                        self._log_handshake_error(exc.status)
                except Exception as exc:
                    failure_reason = self._plain_reason(
                        str(exc),
                        (
                            "Highrise refused the connection: ",
                            "Highrise stopped the bot: ",
                        ),
                    )
                    if phase is None:
                        log.warning("Connection problem: %s", exc)

                if phase == "move" and failure_reason is not None:
                    current = self._move
                    if (
                        current is not None
                        and current.target_room_id == room_id
                        and current.failure is None
                    ):
                        log.warning(
                            "Could not enter room %s: %s. Going back to the old room.",
                            room_id,
                            failure_reason,
                        )
                        current.failure = failure_reason
                        self.room_id = current.old_room_id
                    # Try the old room right away, without a long wait.
                    continue

                if phase == "return" and failure_reason is not None:
                    log.warning("Could not return to the old room yet: %s", failure_reason)

                if (
                    time.monotonic() - started >= STABLE_CONNECTION_SECONDS
                    and failure_reason is None
                ):
                    backoff = RECONNECT_BASE_SECONDS
                if phase == "return":
                    backoff = RECONNECT_BASE_SECONDS
                if self._move is not None and self._move.failure is None:
                    # A move was requested while the bot was between connections.
                    backoff = min(backoff, 0.2)
                log.info("Reconnecting in %.1f seconds...", backoff)
                await self._sleep_or_wake(backoff)
                backoff = min(backoff * 1.5, RECONNECT_MAX_SECONDS)

    async def move_to_room(
        self, target_room_id: str, timeout: float = MOVE_TIMEOUT
    ) -> MoveResult:
        """Move the bot to another room and rebuild the connection there.

        On success the bot is connected in the new room and the old room
        connection is gone. On failure the bot goes back to the old room and
        the result says why in plain words. A failed move does not raise.
        """
        if self._move is not None:
            return MoveResult(False, "I am already moving to another room.")
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[MoveResult] = loop.create_future()
        move = _Move(
            old_room_id=self.room_id,
            target_room_id=target_room_id,
            future=fut,
        )
        self._move = move
        self.room_id = target_room_id
        log.info("Leaving room %s for room %s...", move.old_room_id, target_room_id)
        ws = self._ws
        if ws is not None and not ws.closed:
            await self._safe_close(ws)
        self._wake.set()
        try:
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            if self._move is move:
                self._move = None
            if self.room_id == target_room_id:
                self.room_id = move.old_room_id
                ws = self._ws
                if ws is not None and not ws.closed:
                    await self._safe_close(ws)
                self._wake.set()
            return MoveResult(
                False,
                "Highrise did not answer in time. Check the internet and try again.",
            )

    def _notify_joined(self, room_id: str) -> None:
        """Tell a waiting move call that a connection attempt succeeded."""
        move = self._move
        if move is None:
            return
        if room_id == move.target_room_id:
            self._move = None
            if not move.future.done():
                move.future.set_result(MoveResult(True))
        elif room_id == move.old_room_id and move.failure is not None:
            self._move = None
            if not move.future.done():
                move.future.set_result(MoveResult(False, move.failure))

    def _fail_move(self, reason: str) -> None:
        move = self._move
        if move is not None:
            self._move = None
            if not move.future.done():
                move.future.set_result(MoveResult(False, reason))

    @staticmethod
    def _plain_reason(text: str, prefixes=()) -> str:
        if isinstance(prefixes, str):
            prefixes = (prefixes,)
        stripped = text.strip()
        matched = False
        for prefix in prefixes:
            if stripped.startswith(prefix):
                stripped = stripped[len(prefix):]
                matched = True
                break
        stripped = stripped.strip().rstrip(".")
        if matched and stripped:
            return f"Highrise said no: {stripped}."
        return "Highrise did not answer, or the internet is down."

    @staticmethod
    def _log_handshake_error(status: int) -> None:
        if status in (401, 403):
            log.error(
                "Highrise rejected the connection (HTTP %s). "
                "Check the API token, the room ID, and the bot's "
                "designer rights in the room.",
                status,
            )
        else:
            log.warning("Could not connect (HTTP %s).", status)

    @staticmethod
    def _plain_handshake_error(status: int) -> str:
        if status in (401, 403):
            return "I do not have designer rights in that room, or its Room ID is wrong."
        if status == 404:
            return "That room was not found. Check its Room ID in my list."
        return (
            f"Highrise would not let me in (code {status}). "
            "Check the Room ID and my designer rights."
        )

    async def _sleep_or_wake(self, seconds: float) -> None:
        self._wake.clear()
        if self._move is not None:
            return
        try:
            await asyncio.wait_for(self._wake.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass

    async def _run_once(self, session: aiohttp.ClientSession, room_id: str) -> None:
        headers = {
            "room-id": room_id,
            "api-token": self.api_token,
            "user-agent": USER_AGENT,
        }
        self._fatal = None
        self._ready = False
        async with session.ws_connect(self._ws_url(), headers=headers) as ws:
            self._ws = ws
            try:
                first = await ws.receive(timeout=FIRST_FRAME_TIMEOUT)
                if first.type != aiohttp.WSMsgType.TEXT:
                    raise ConnectionError("Highrise closed the connection during setup.")
                try:
                    meta = json.loads(first.data)
                except ValueError as exc:
                    raise ConnectionError("Highrise sent an unreadable first message.") from exc
                if not isinstance(meta, dict):
                    raise ConnectionError("Highrise sent an unreadable first message.")

                if meta.get("_type") == "Error":
                    message = str(meta.get("message", "connection refused"))
                    if meta.get("do_not_reconnect"):
                        raise FatalBotError(f"Highrise stopped the bot: {message}")
                    raise ConnectionError(f"Highrise refused the connection: {message}")
                if meta.get("_type") != "SessionMetadata":
                    raise ConnectionError("Unexpected first message from Highrise.")

                self.my_id = str(meta.get("user_id") or "") or None
                room_info = meta.get("room_info") or {}
                owner_id = room_info.get("owner_id") if isinstance(room_info, dict) else None
                self.owner_id = str(owner_id) if owner_id else None
                self.room_name = room_info.get("room_name") if isinstance(room_info, dict) else None
                limits = meta.get("rate_limits")
                self.rate_limits = limits if isinstance(limits, dict) else {}
                self._connected_at = time.monotonic()
                self._ready = True
                log.info(
                    "Joined room '%s' as bot user %s.",
                    self.room_name or "(unknown room)",
                    self.my_id or "(unknown id)",
                )
                self._notify_joined(room_id)

                keepalive = asyncio.create_task(self._keepalive(ws))
                try:
                    while True:
                        frame = await ws.receive(timeout=READ_TIMEOUT)
                        if frame.type == aiohttp.WSMsgType.TEXT:
                            self._handle_frame(frame.data)
                            if self._fatal is not None:
                                raise self._fatal
                        elif frame.type == aiohttp.WSMsgType.BINARY:
                            continue
                        elif frame.type in (
                            aiohttp.WSMsgType.CLOSE,
                            aiohttp.WSMsgType.CLOSING,
                            aiohttp.WSMsgType.CLOSED,
                        ):
                            if self._fatal is not None:
                                raise self._fatal
                            log.info("Highrise closed the connection.")
                            return
                        elif frame.type == aiohttp.WSMsgType.ERROR:
                            raise ConnectionError(str(ws.exception() or "socket error"))
                finally:
                    keepalive.cancel()
            finally:
                self._fail_pending()
                self._ws = None
                self._ready = False

    async def _keepalive(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        try:
            while True:
                await asyncio.sleep(KEEPALIVE_INTERVAL)
                async with self._send_lock:
                    if ws.closed:
                        return
                    await ws.send_json({"_type": "KeepaliveRequest"})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.debug("Keepalive stopped: %s", exc)

    def _fail_pending(self) -> None:
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.set_result({"_type": "Error", "message": "Connection lost."})
        self._pending.clear()

    # ---- incoming frames -------------------------------------------------

    def _handle_frame(self, raw: str) -> None:
        try:
            frame = json.loads(raw)
        except ValueError:
            log.debug("Ignored a non-JSON frame.")
            return
        if not isinstance(frame, dict):
            return

        ftype = frame.get("_type")
        rid = frame.get("rid")
        if rid is not None and str(rid) in self._pending:
            fut = self._pending.get(str(rid))
            if fut is not None and not fut.done():
                fut.set_result(frame)
            return

        if ftype == "Error":
            message = str(frame.get("message", "server error"))
            if frame.get("do_not_reconnect"):
                self._fatal = FatalBotError(f"Highrise stopped the bot: {message}")
            else:
                log.warning("Highrise error: %s", message)
            ws = self._ws
            if ws is not None and not ws.closed:
                asyncio.create_task(self._safe_close(ws))
            return

        if ftype == "ChatEvent":
            user = _parse_user(frame.get("user"))
            message = frame.get("message")
            if user is None or not isinstance(message, str):
                return
            if user.id == self.my_id or frame.get("whisper"):
                return
            self._spawn(self.bot.on_chat(user, message))
        elif ftype == "TipReactionEvent":
            sender = _parse_user(frame.get("sender"))
            receiver = _parse_user(frame.get("receiver"))
            item = frame.get("item")
            if sender is not None and receiver is not None and isinstance(item, dict):
                self._spawn(self.bot.on_tip(sender, receiver, item))

    async def _safe_close(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        try:
            await ws.close()
        except Exception:
            pass

    def _spawn(self, coro: Awaitable[None]) -> None:
        task = asyncio.create_task(self._guard(coro))
        self._handler_tasks.add(task)
        task.add_done_callback(self._handler_tasks.discard)

    @staticmethod
    async def _guard(coro: Awaitable[None]) -> None:
        try:
            await coro
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Handler error")


# --------------------------------------------------------------------------
# Bot state and helpers
# --------------------------------------------------------------------------


@dataclass
class QueueItem:
    user_id: str
    username: str
    song: str
    added_at: float


@dataclass
class SkipVote:
    track: str
    started_at: float
    eligible: int
    voters: set[str] = field(default_factory=set)


def pack_messages(
    header: str,
    items: list[str],
    sep: str = " | ",
    limit: int = MAX_CHAT_CHARS,
) -> list[str]:
    """Join items into chat messages that fit the chat length limit."""
    if not items:
        return []
    messages: list[str] = []
    current = header
    has_item = False
    for item in items:
        candidate = f"{current}{sep}{item}" if has_item else f"{current} {item}".strip()
        if has_item and len(candidate) > limit:
            messages.append(current)
            current = item
        else:
            current = candidate
        has_item = True
    if has_item:
        messages.append(current)
    return messages


def match_trigger(text: str, trigger: str) -> str | None:
    """Return the words after a chat trigger, or None if the text does not match.

    Case does not matter. "Aye DJ!" also matches "aye dj main room" and
    "Aye DJ! main room".
    """
    collapsed = " ".join(text.split())
    lowered = collapsed.lower()
    normalized_trigger = " ".join(trigger.lower().split())
    if not normalized_trigger:
        return None
    candidates = [normalized_trigger]
    bare = normalized_trigger.rstrip("!")
    if bare and bare != normalized_trigger:
        candidates.append(bare)
    for candidate in candidates:
        if lowered == candidate:
            return ""
        if lowered.startswith(candidate):
            rest_lower = lowered[len(candidate):]
            if rest_lower and rest_lower[0] in " !,.:;-":
                # Keep the writer's own capitals for the words after the trigger.
                rest = collapsed[len(candidate):]
                return rest.lstrip(" !,.:;-").strip()
    return None


# --------------------------------------------------------------------------
# Bot
# --------------------------------------------------------------------------


class RoomBot:
    def __init__(self, config: Config, api: BotAPI | None = None):
        self.config = config
        self.api = api

        # DJ state (kept in memory; it survives a reconnect in the same run).
        self.now_playing: str | None = None
        self.now_playing_by: str | None = None
        self.queue: deque[QueueItem] = deque()
        self._vote: SkipVote | None = None

        # Chat output pacing.
        self._last_chat_at = 0.0

        # Cooldowns and small caches.
        self._last_shoutout_at = 0.0
        self._tip_cooldowns: dict[str, float] = {}
        self._privilege_cache: dict[str, tuple[float, bool]] = {}

        # Room hopping.
        self._moving = False
        self._last_move_at = 0.0
        self._guest_move_reply: dict[str, float] = {}

    # ---- outgoing chat ---------------------------------------------------

    async def say(self, text: str, whisper_to: str | None = None) -> None:
        """Send a room message or a whisper. Never raises."""
        text = " ".join(text.split())
        if len(text) > MAX_CHAT_CHARS:
            text = text[: MAX_CHAT_CHARS - 3].rstrip() + "..."
        api = self.api
        if not text or api is None:
            return
        async with api._chat_lock:
            wait = self._last_chat_at + CHAT_MIN_INTERVAL - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                if whisper_to:
                    await api.send_whisper(whisper_to, text)
                else:
                    await api.chat(text)
            except Exception as exc:  # a failed message must not stop the bot
                log.warning("Could not send chat message: %s", exc)
            finally:
                self._last_chat_at = time.monotonic()

    # ---- incoming chat ---------------------------------------------------

    async def on_chat(self, user: User, message: str) -> None:
        try:
            await self.handle_chat(user, message)
        except Exception:
            # Never let one bad command crash the bot connection.
            log.exception("Error while handling chat from %s", user.username)

    async def handle_chat(self, user: User, message: str) -> None:
        prefix = self.config.prefix
        text = message.strip()
        move_cmd = self.config.commands.get("move")
        if move_cmd is not None and move_cmd.enabled:
            move_args = match_trigger(text, move_cmd.name)
            if move_args is not None:
                await self._cmd_move(user, move_args, move_cmd)
                return
        if not prefix or not text.startswith(prefix):
            return
        body = text[len(prefix):].strip()
        if not body:
            return
        parts = body.split(maxsplit=1)
        cmd = self.config.command(parts[0])
        if cmd is None:
            return
        args = parts[1].strip() if len(parts) > 1 else ""
        handler = getattr(self, f"_cmd_{cmd.key}")
        await handler(user, args, cmd)

    # ---- helpers ---------------------------------------------------------

    def _reset_vote(self) -> None:
        self._vote = None

    async def _find_user(self, username: str) -> User | None:
        api = self.api
        if api is None:
            return None
        try:
            users = await asyncio.wait_for(api.get_room_users(), timeout=API_TIMEOUT)
        except Exception as exc:
            log.warning("Could not list room users: %s", exc)
            return None
        wanted = username.strip().lstrip("@").lower()
        for candidate in users:
            if candidate.username.strip().lower() == wanted:
                return candidate
        return None

    async def _count_listeners(self) -> int:
        """Count people in the room who are not the bot."""
        api = self.api
        if api is None:
            return 1
        try:
            users = await asyncio.wait_for(api.get_room_users(), timeout=API_TIMEOUT)
        except Exception as exc:
            log.warning("Could not count room users: %s", exc)
            return 1
        people = sum(1 for user in users if user.id != api.my_id)
        return max(1, people)

    async def is_designer(self, user: User) -> bool:
        """Room owner, room designer/moderator, or a name in config designers."""
        api = self.api
        if api is None:
            return False
        if user.id == api.owner_id:
            return True
        if user.username.strip().lower() in self.config.designers:
            return True
        now = time.monotonic()
        cached = self._privilege_cache.get(user.id)
        if cached and cached[0] > now:
            return cached[1]
        allowed = False
        try:
            perm = await asyncio.wait_for(
                api.get_room_privilege(user.id), timeout=API_TIMEOUT
            )
            allowed = bool(perm.get("designer") or perm.get("moderator"))
        except Exception as exc:
            log.debug("Privilege check failed for %s: %s", user.username, exc)
        self._privilege_cache[user.id] = (now + PRIVILEGE_CACHE_SECONDS, allowed)
        return allowed

    async def require_designer(self, user: User, whisper: bool = True) -> bool:
        if await self.is_designer(user):
            return True
        await self.say(
            "Only room staff can use that command.",
            whisper_to=user.id if whisper else None,
        )
        return False

    # ---- help and rules --------------------------------------------------

    def _help_item(self, key: str) -> str:
        cmd = self.config.commands[key]
        if key == "move":
            return f"{cmd.name} <room name> - {COMMAND_HELP[key]}"
        return f"{self.config.prefix}{cmd.name} - {COMMAND_HELP[key]}"

    async def _cmd_help(self, user: User, args: str, cmd: Command) -> None:
        public_items = [
            self._help_item(key)
            for key in PUBLIC_COMMANDS
            if self.config.cmd_enabled(key)
        ]
        for text in pack_messages("Commands:", public_items):
            await self.say(text)

        if await self.is_designer(user):
            staff_items = [
                self._help_item(key)
                for key in STAFF_COMMANDS
                if self.config.cmd_enabled(key)
            ]
            for text in pack_messages("Staff commands:", staff_items):
                await self.say(text, whisper_to=user.id)

    async def _cmd_rules(self, user: User, args: str, cmd: Command) -> None:
        await self.say(f"📜 Room rules: {self.config.rules}")

    # ---- DJ: queue -------------------------------------------------------

    async def _cmd_request(self, user: User, args: str, cmd: Command) -> None:
        prefix = self.config.prefix
        song = " ".join(args.split())
        if not song:
            await self.say(
                f"Type {prefix}{cmd.name} <song or artist> to add a song.",
                whisper_to=user.id,
            )
            return
        if len(song) > MAX_SONG_CHARS:
            song = song[:MAX_SONG_CHARS].rstrip()
        for item in self.queue:
            if item.user_id == user.id and item.song.lower() == song.lower():
                await self.say(
                    f"@{user.username}, that song is already in the queue.",
                    whisper_to=user.id,
                )
                return
        if len(self.queue) >= self.config.queue_limit:
            await self.say(
                "The queue is full right now. Try again after the next song.",
                whisper_to=user.id,
            )
            return
        self.queue.append(
            QueueItem(
                user_id=user.id,
                username=user.username,
                song=song,
                added_at=time.time(),
            )
        )
        position = len(self.queue)
        await self.say(
            f"🎵 Added to the queue (#{position}): {song} — requested by @{user.username}"
        )

    async def _cmd_queue(self, user: User, args: str, cmd: Command) -> None:
        prefix = self.config.prefix
        if self.now_playing:
            await self.say(f"🎧 Now playing: {self.now_playing}")
        else:
            await self.say("🎧 Now playing: nothing set yet.")

        upcoming = list(self.queue)
        if not upcoming:
            request_name = self.config.cmd_name("request")
            await self.say(
                f"Queue is empty. Use {prefix}{request_name} <song> to add one!"
            )
            return
        shown = upcoming[:5]
        parts = [
            f"{index + 1}. {item.song} (@{item.username})"
            for index, item in enumerate(shown)
        ]
        chunks = pack_messages(f"Up next ({len(upcoming)}):", parts, sep="; ")
        hidden = len(upcoming) - len(shown)
        if hidden > 0:
            chunks[-1] += f" (+{hidden} more)"
        for text in chunks:
            await self.say(text)

    async def _cmd_next(self, user: User, args: str, cmd: Command) -> None:
        prefix = self.config.prefix
        if not self.queue:
            request_name = self.config.cmd_name("request")
            await self.say(
                f"Nothing is queued. Use {prefix}{request_name} <song> to add one!"
            )
            return
        item = self.queue[0]
        await self.say(
            f"⏭️ Up next: {item.song} — requested by @{item.username}"
        )

    async def _cmd_nowplaying(self, user: User, args: str, cmd: Command) -> None:
        if not await self.require_designer(user, whisper=False):
            return
        prefix = self.config.prefix
        song = " ".join(args.split())
        if not song:
            await self.say(
                f"Type {prefix}{cmd.name} <song> to set what is playing now."
            )
            return
        if len(song) > MAX_SONG_CHARS:
            song = song[:MAX_SONG_CHARS].rstrip()
        self.now_playing = song
        self.now_playing_by = user.username
        self._reset_vote()
        await self.say(f"🎧 NOW PLAYING: {song} — set by @{user.username}")

    async def _advance(self, announcement: str) -> None:
        """Move the bot's list to the next queued song and announce it.

        The bot cannot control real music. The human DJ still changes the song
        in the room's music player.
        """
        self._reset_vote()
        if self.queue:
            item = self.queue.popleft()
            self.now_playing = item.song
            self.now_playing_by = item.username
            await self.say(
                f"{announcement} Now playing: {item.song} — requested by @{item.username}"
            )
        else:
            self.now_playing = None
            self.now_playing_by = None
            request_name = self.config.cmd_name("request")
            await self.say(
                f"{announcement} Queue is empty. Use "
                f"{self.config.prefix}{request_name} <song> to add one!"
            )

    async def _cmd_skip(self, user: User, args: str, cmd: Command) -> None:
        if not await self.require_designer(user, whisper=False):
            return
        if not self.now_playing and not self.queue:
            await self.say("Nothing to skip. The queue is empty.")
            return
        if self.now_playing:
            announcement = f'⏭️ DJ @{user.username} skipped "{self.now_playing}".'
        else:
            announcement = f"⏭️ DJ @{user.username} started the next song."
        await self._advance(announcement)

    async def _cmd_remove(self, user: User, args: str, cmd: Command) -> None:
        if not await self.require_designer(user, whisper=True):
            return
        prefix = self.config.prefix
        if not args.strip():
            await self.say(
                f"Type {prefix}{cmd.name} <number> to remove a queued song.",
                whisper_to=user.id,
            )
            return
        try:
            number = int(args.split()[0].lstrip("#"))
        except ValueError:
            number = 0
        if number < 1 or number > len(self.queue):
            await self.say(
                f"There is no song #{number} in the queue.", whisper_to=user.id
            )
            return
        removed = self.queue[number - 1]
        del self.queue[number - 1]
        await self.say(
            f'🗑️ Removed "{removed.song}" from the queue (was #{number}).'
        )

    async def _cmd_clearqueue(self, user: User, args: str, cmd: Command) -> None:
        if not await self.require_designer(user, whisper=True):
            return
        count = len(self.queue)
        if count == 0:
            await self.say("The queue is already empty.", whisper_to=user.id)
            return
        self.queue.clear()
        await self.say(f"🗑️ Queue cleared by @{user.username} ({count} songs removed).")

    # ---- DJ: vote skip ---------------------------------------------------

    def _vote_threshold(self, vote: SkipVote) -> int:
        needed = math.ceil(vote.eligible * self.config.vote_percent / 100)
        threshold = max(self.config.vote_min_votes, needed)
        return max(1, min(vote.eligible, threshold))

    async def _cmd_voteskip(self, user: User, args: str, cmd: Command) -> None:
        prefix = self.config.prefix
        if not self.now_playing:
            await self.say(
                "Nothing is playing right now, so there is nothing to skip.",
                whisper_to=user.id,
            )
            return

        now = time.monotonic()
        vote = self._vote
        if vote is not None and (
            vote.track != self.now_playing
            or now - vote.started_at > self.config.vote_window
        ):
            vote = None
            self._vote = None

        if vote is None:
            eligible = await self._count_listeners()
            vote = SkipVote(track=self.now_playing, started_at=now, eligible=eligible)
            self._vote = vote

        threshold = self._vote_threshold(vote)
        if user.id in vote.voters:
            left = max(0, int(self.config.vote_window - (now - vote.started_at)))
            await self.say(
                f'You already voted to skip "{vote.track}". '
                f"{len(vote.voters)}/{threshold} votes, {left}s left.",
                whisper_to=user.id,
            )
            return

        vote.voters.add(user.id)
        if len(vote.voters) >= threshold:
            self._vote = None
            text = (
                f'🗳️ Vote passed: {len(vote.voters)} of {vote.eligible} want to skip '
                f'"{vote.track}". DJ, please skip it!'
            )
            if self.queue:
                upcoming = self.queue[0]
                if upcoming.song.lower() != vote.track.lower():
                    text += f" Up next: {upcoming.song} (@{upcoming.username})."
            await self.say(text)
        else:
            await self.say(
                f'🗳️ Skip vote for "{vote.track}": {len(vote.voters)}/{threshold} votes. '
                f"Type {prefix}{cmd.name} in the next {self.config.vote_window}s."
            )

    # ---- room hopping ----------------------------------------------------

    async def _cmd_move(self, user: User, args: str, cmd: Command) -> None:
        if not await self.is_designer(user):
            now = time.monotonic()
            last = self._guest_move_reply.get(user.id, 0.0)
            if now - last >= self.config.move_guest_cooldown:
                self._guest_move_reply[user.id] = now
                await self.say(
                    "Only the room owner or staff can move me to another room.",
                    whisper_to=user.id,
                )
            return
        if self._moving:
            await self.say(
                "Hold on, I am already moving to another room.", whisper_to=user.id
            )
            return
        now = time.monotonic()
        elapsed = now - self._last_move_at
        if elapsed < self.config.move_cooldown:
            wait = int(math.ceil(self.config.move_cooldown - elapsed))
            await self.say(
                f"Easy! Wait {wait}s before moving me again.", whisper_to=user.id
            )
            return
        wanted = " ".join(args.split())
        if not wanted:
            names = ", ".join(room.name for room in self.config.rooms)
            if not names:
                names = "(no rooms in my list yet)"
            await self.say(
                f'Say "{cmd.name} <room name>". My rooms: {names}.',
                whisper_to=user.id,
            )
            return
        room = self.config.find_room(wanted)
        if room is None:
            await self.say(
                f'I do not have access to "{wanted}". '
                "Ask Markk to add that room to my list."
            )
            return
        api = self.api
        if api is None:
            return
        if room.room_id == api.room_id:
            await self.say(f"I am already in {room.name}!", whisper_to=user.id)
            return

        self._moving = True
        self._last_move_at = time.monotonic()
        try:
            result = await api.move_to_room(room.room_id)
        except Exception as exc:
            log.warning("Move to %s failed: %s", room.name, exc)
            result = MoveResult(
                False, "Highrise did not answer, or the internet is down."
            )
        finally:
            self._moving = False

        if result.ok:
            if self.queue:
                queue_note = (
                    f"My queue came with me ({len(self.queue)} song(s) waiting)."
                )
            else:
                queue_note = "My queue is empty. Add songs with requests!"
            help_name = self.config.cmd_name("help")
            await self.say(
                f"🎧 Aye! {self.config.bot_name} is here in {room.name}! "
                f"{queue_note} Type {self.config.prefix}{help_name} to see my commands."
            )
        else:
            await self.say(
                f"I could not move to {room.name}. {result.reason} I stayed here."
            )

    # ---- fun: shoutouts, tips, thanks ------------------------------------

    async def _cmd_shoutout(self, user: User, args: str, cmd: Command) -> None:
        if not await self.require_designer(user, whisper=True):
            return
        prefix = self.config.prefix
        text = " ".join(args.split())
        if not text:
            await self.say(
                f"Type {prefix}{cmd.name} <message> to shout it out.",
                whisper_to=user.id,
            )
            return
        now = time.monotonic()
        elapsed = now - self._last_shoutout_at
        if elapsed < self.config.shoutout_cooldown:
            wait = int(self.config.shoutout_cooldown - elapsed) + 1
            await self.say(
                f"Shoutout cooldown: try again in {wait}s.", whisper_to=user.id
            )
            return
        self._last_shoutout_at = now
        await self.say(f"📣 SHOUTOUT from @{user.username}: {text}")

    async def _cmd_tip(self, user: User, args: str, cmd: Command) -> None:
        await self._cheer(user, args, cmd, "tip")

    async def _cmd_thanks(self, user: User, args: str, cmd: Command) -> None:
        await self._cheer(user, args, cmd, "thanks")

    async def _cheer(self, user: User, args: str, cmd: Command, kind: str) -> None:
        prefix = self.config.prefix
        target_name, _, reason = args.strip().partition(" ")
        target_name = target_name.strip().lstrip("@")
        if not target_name:
            await self.say(
                f"Type {prefix}{cmd.name} @username [reason] to give a cheer.",
                whisper_to=user.id,
            )
            return
        now = time.monotonic()
        if now - self._tip_cooldowns.get(user.id, 0.0) < self.config.tip_cooldown:
            await self.say(
                "Easy there! Wait a moment before the next tip.", whisper_to=user.id
            )
            return
        target = await self._find_user(target_name)
        if target is None:
            await self.say(
                f"I don't see @{target_name} in the room right now.",
                whisper_to=user.id,
            )
            return
        if target.id == user.id:
            await self.say(
                "You can't tip yourself, legend. Tip someone else!", whisper_to=user.id
            )
            return
        self._tip_cooldowns[user.id] = now
        reason = " ".join(reason.split())[:MAX_REASON_CHARS]
        if self.api is not None:
            try:
                await asyncio.wait_for(
                    self.api.react("heart", target.id), timeout=API_TIMEOUT
                )
            except Exception as exc:
                log.warning("Could not send reaction: %s", exc)
        if kind == "thanks":
            text = f"💝 @{user.username} says thanks to @{target.username}!"
        else:
            text = f"💝 @{user.username} tipped @{target.username}!"
        if reason:
            text += f' "{reason}"'
        await self.say(text)

    async def on_tip(self, sender: User, receiver: User, tip: dict) -> None:
        try:
            api = self.api
            if api is None or receiver.id != api.my_id or sender.id == api.my_id:
                return
            now = time.monotonic()
            key = f"tip:{sender.id}"
            if now - self._tip_cooldowns.get(key, 0.0) < self.config.tip_cooldown:
                return
            self._tip_cooldowns[key] = now
            try:
                await asyncio.wait_for(
                    api.react("heart", sender.id), timeout=API_TIMEOUT
                )
            except Exception as exc:
                log.warning("Could not send reaction: %s", exc)
            if tip.get("id"):
                thanks = f"💖 Thank you @{sender.username} for the gift! You're the best!"
            else:
                amount = tip.get("amount", 1)
                currency = tip.get("type", "gold")
                thanks = (
                    f"💖 Thank you @{sender.username} for the {amount} {currency}! "
                    "You're the best!"
                )
            await self.say(thanks)
        except Exception:
            log.exception("Error while handling a tip")

    # ---- moderation ------------------------------------------------------

    async def _cmd_mute(self, user: User, args: str, cmd: Command) -> None:
        await self._moderate(user, args, cmd, "mute")

    async def _cmd_kick(self, user: User, args: str, cmd: Command) -> None:
        await self._moderate(user, args, cmd, "kick")

    async def _cmd_ban(self, user: User, args: str, cmd: Command) -> None:
        await self._moderate(user, args, cmd, "ban")

    async def _moderate(
        self, user: User, args: str, cmd: Command, action: str
    ) -> None:
        if not await self.require_designer(user, whisper=True):
            return
        prefix = self.config.prefix
        parts = args.split()
        if not parts:
            await self.say(
                f"Type {prefix}{cmd.name} <@username>"
                + (" [minutes]" if action == "mute" else ""),
                whisper_to=user.id,
            )
            return
        target_name = parts[0].lstrip("@")
        minutes = DEFAULT_MUTE_MINUTES
        if action == "mute" and len(parts) > 1:
            try:
                minutes = int(parts[1])
            except ValueError:
                await self.say(
                    f"Give minutes as a number, like: {prefix}{cmd.name} @name "
                    f"{DEFAULT_MUTE_MINUTES}",
                    whisper_to=user.id,
                )
                return
            if minutes < 1 or minutes > MAX_MUTE_MINUTES:
                await self.say(
                    f"Minutes must be between 1 and {MAX_MUTE_MINUTES}.",
                    whisper_to=user.id,
                )
                return

        target = await self._find_user(target_name)
        if target is None:
            await self.say(
                f"I don't see @{target_name} in the room right now.",
                whisper_to=user.id,
            )
            return
        api = self.api
        if api is None:
            return
        if target.id == api.my_id:
            await self.say("I can't moderate myself. Nice try!", whisper_to=user.id)
            return
        if (
            target.id == api.owner_id
            or target.username.strip().lower() in self.config.designers
        ):
            await self.say(
                f"@{target.username} is room staff, so I won't {action} them.",
                whisper_to=user.id,
            )
            return

        try:
            if action == "mute":
                await asyncio.wait_for(
                    api.moderate_room(target.id, "mute", minutes * 60),
                    timeout=REQUEST_TIMEOUT,
                )
                await self.say(
                    f"🔇 @{target.username} was muted for {minutes} min by @{user.username}."
                )
            elif action == "kick":
                await asyncio.wait_for(
                    api.moderate_room(target.id, "kick"), timeout=REQUEST_TIMEOUT
                )
                await self.say(
                    f"👢 @{target.username} was kicked by @{user.username}."
                )
            elif action == "ban":
                await asyncio.wait_for(
                    api.moderate_room(target.id, "ban"), timeout=REQUEST_TIMEOUT
                )
                await self.say(
                    f"⛔ @{target.username} was banned by @{user.username}."
                )
        except Exception as exc:
            log.warning("Moderation '%s' failed for %s: %s", action, target.username, exc)
            await self.say(
                f"Sorry, I could not {action} @{target.username}. "
                "Check my designer rights and try again.",
                whisper_to=user.id,
            )


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------


def normalize_room_id(value: str) -> str:
    """Accept a room ID or a full share link and return the ID part."""
    text = value.strip()
    if "/" in text:
        text = text.split("?", 1)[0].split("#", 1)[0].rstrip("/")
        text = text.rsplit("/", 1)[-1]
    return text.strip()


def main() -> None:
    # Real environment variables win. A local .env file fills the gaps.
    load_dotenv(dotenv_path=ENV_PATH)

    token = os.environ.get("HIGHRISE_API_TOKEN", "").strip()
    room_id = normalize_room_id(os.environ.get("HIGHRISE_ROOM_ID", ""))

    if not token or not room_id:
        print("Missing HIGHRISE_API_TOKEN or HIGHRISE_ROOM_ID.")
        print("Copy .env.example to .env, fill in both values, then run: python bot.py")
        raise SystemExit(1)

    try:
        config = load_config()
    except Exception as exc:
        print(f"Could not read {CONFIG_PATH.name}: {exc}")
        print("Fix the JSON in config.json, then run: python bot.py")
        raise SystemExit(1)

    bot = RoomBot(config)
    api = BotAPI(room_id, token, bot)
    bot.api = api

    print("Starting the room bot. Keep this window open to stay in the room.")
    try:
        asyncio.run(api.run())
    except FatalBotError as exc:
        print(f"The bot stopped: {exc}")
        raise SystemExit(1)
    except KeyboardInterrupt:
        print("Bot stopped.")


if __name__ == "__main__":
    main()
