"""Official Highrise Bot API WebSocket client (raw protocol).

The same frames as the official Python SDK: SessionMetadata first, then room
events tagged with `_type`. Requests carry a `rid`; the matching response
carries the same `rid`. This module also handles auto-reconnect and safe room
moves with fallback to the old room.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import os
import time
from dataclasses import dataclass
from typing import Any, Awaitable

import aiohttp

log = logging.getLogger("roombot")

# Official Bot API endpoint and protocol limits.
DEFAULT_API_URL = "wss://highrise.game/web/botapi"
USER_AGENT = "highrise-room-bot/1.0 (official Highrise Bot API)"
SUBSCRIBED_EVENTS = "chat,tip_reaction,user_joined,user_left"
KEEPALIVE_INTERVAL = 10.0  # API requires a keepalive every 15 seconds
FIRST_FRAME_TIMEOUT = 20.0
READ_TIMEOUT = 30.0
REQUEST_TIMEOUT = 10.0
MOVE_TIMEOUT = 30.0

# Reconnect pacing (seconds).
RECONNECT_BASE_SECONDS = 2.0
RECONNECT_MAX_SECONDS = 30.0
STABLE_CONNECTION_SECONDS = 60.0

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
        elif ftype == "UserJoinedEvent":
            user = _parse_user(frame.get("user"))
            if user is not None and user.id != self.my_id:
                self._spawn(self.bot.on_user_join(user))
        elif ftype == "UserLeftEvent":
            user = _parse_user(frame.get("user"))
            if user is not None and user.id != self.my_id:
                self._spawn(self.bot.on_user_leave(user))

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
