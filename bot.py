"""Room bot for Markk's Highrise room.

Talks to the official Highrise Bot API over a WebSocket (the same protocol as
the official Python SDK) and joins the room as the bot's own avatar. The bot
keeps the connection alive, reconnects by itself when the link drops, and
listens for chat, tip, and room join/leave events.

DJ da Bot is the door guy of the room. What the bot can do: welcome new people,
say goodbye when they leave, answer hi/hello, show help and rules, tip/thanks
cheers, shoutouts, staff announcements (say), staff moderation (mute, kick,
ban), and room hopping to the rooms listed in config.json.

What the bot cannot do: the official Bot API has no music playback or audio
control. The bot does not play, queue, or skip music at all. A human DJ plays
songs in the room's own music player.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from highrise_api import BotAPI, FatalBotError, MoveResult, User

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("roombot")

CONFIG_PATH = Path(__file__).with_name("config.json")
ENV_PATH = Path(__file__).with_name(".env")

# API docs: keep outgoing requests at about 1 per second or slower.
CHAT_MIN_INTERVAL = 1.1
MAX_CHAT_CHARS = 200
MAX_REASON_CHARS = 80
DEFAULT_MUTE_MINUTES = 10
MAX_MUTE_MINUTES = 1440
API_TIMEOUT = 5.0
REQUEST_TIMEOUT = 10.0
PRIVILEGE_CACHE_SECONDS = 60.0

# Internal command keys, in help order.
PUBLIC_COMMANDS = [
    "help",
    "hi",
    "hello",
    "tip",
    "thanks",
    "rules",
]
STAFF_COMMANDS = [
    "move",
    "say",
    "shoutout",
    "mute",
    "kick",
    "ban",
]
ALL_COMMANDS = PUBLIC_COMMANDS + STAFF_COMMANDS

# Public commands share one per-person rate limit so nobody can spam DJ.
RATE_LIMITED_COMMANDS = {"help", "hi", "hello", "tip", "thanks", "rules"}

COMMAND_HELP = {
    "help": "show what I can do",
    "hi": "say hi to me",
    "hello": "say hello to me",
    "tip": "<@user> [reason] send a tip cheer",
    "thanks": "<@user> [reason] say thanks",
    "rules": "show room rules",
    "move": "move me to another of Markk's rooms (staff, no prefix)",
    "say": "<text> say it out loud for the room (staff)",
    "shoutout": "<message> send a room shoutout (staff)",
    "mute": "<@user> [minutes] mute a user (staff)",
    "kick": "<@user> kick a user (staff)",
    "ban": "<@user> ban a user (staff)",
}

# Default wording for every message the bot says. Markk can change any of
# these in the "messages" block of config.json. Placeholders in braces are
# filled in when the bot speaks: {name}, {bot}, {prefix}, {room}, {text}.
DEFAULT_MESSAGES = {
    "rules": "1) Be kind. 2) No spam. 3) No hate. 4) Enjoy the music and have fun.",
    "welcome": (
        "👋 Welcome to the room, {name}! I am DJ da Bot. Have fun and be kind. "
        "Type {prefix}help to see what I can do."
    ),
    "goodbye": "👋 Bye {name}! DJ da Bot says thanks for stopping by!",
    "hello": (
        "👋 Hey {name}! Good to see you. I am DJ da Bot, the door guy. "
        "Type {prefix}help to see what I can do."
    ),
    "help": "🤖 DJ da Bot can do:",
    "help_staff": "🛠️ DJ da Bot staff commands:",
    "rules_reply": "📜 DJ da Bot room rules: {rules}",
    "say": "📢 {text}",
    "staff_only": "Only room staff can use that command.",
    "move_no_access": (
        'I do not have access to "{room}". Ask Markk to add that room to DJ da Bot\'s list.'
    ),
    "move_already_there": "DJ da Bot is already in {room}!",
    "move_list": 'Say "{command} <room name>". DJ da Bot can go to: {rooms}.',
    "move_guest": "Only the room owner or staff can move DJ da Bot to another room.",
    "move_busy": "Hold on, DJ da Bot is already moving to another room.",
    "move_cooldown": "Easy! Wait {wait}s before moving DJ da Bot again.",
    "move_arrived": (
        "🎧 Aye! DJ da Bot is here in {room}! Type {prefix}help to see my commands."
    ),
    "move_failed": "DJ da Bot could not move to {room}. {reason} I stayed here.",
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
    bot_name: str = "DJ da Bot"
    designers: set[str] = field(default_factory=set)
    messages: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_MESSAGES))
    welcome_enabled: bool = True
    goodbye_enabled: bool = True
    user_cooldown: float = 3.0
    say_cooldown: float = 10.0
    shoutout_cooldown: float = 30.0
    tip_cooldown: float = 15.0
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

    def msg(self, key: str, **values: Any) -> str:
        """Fill a message template from config with the given values."""
        template = self.messages.get(key, DEFAULT_MESSAGES.get(key, ""))
        values.setdefault("bot", self.bot_name)
        values.setdefault("prefix", self.prefix)
        return fill_template(template, **values)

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

    bot_name = str(raw.get("bot_name", "DJ da Bot")).strip() or "DJ da Bot"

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

    move = raw.get("move", {})
    if not isinstance(move, dict):
        move = {}

    say = raw.get("say", {})
    if not isinstance(say, dict):
        say = {}

    features = raw.get("features", {})
    if not isinstance(features, dict):
        features = {}

    rate_limit = raw.get("rate_limit", {})
    if not isinstance(rate_limit, dict):
        rate_limit = {}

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

    def _flag(source: dict, key: str, default: bool = True) -> bool:
        value = source.get(key, default)
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() not in ("false", "no", "off", "0", "")
        return bool(value)

    messages = dict(DEFAULT_MESSAGES)
    messages_raw = raw.get("messages", {})
    if isinstance(messages_raw, dict):
        for key in DEFAULT_MESSAGES:
            value = messages_raw.get(key)
            if isinstance(value, str) and value.strip():
                messages[key] = value

    return Config(
        prefix=prefix,
        bot_name=bot_name,
        designers=designers,
        messages=messages,
        welcome_enabled=_flag(features, "welcome", True),
        goodbye_enabled=_flag(features, "goodbye", True),
        user_cooldown=_number(rate_limit, "user_cooldown_seconds", 3, 0, 3600),
        say_cooldown=_number(say, "cooldown_seconds", 10, 0, 3600),
        shoutout_cooldown=_number(raw, "shoutout_cooldown_seconds", 30, 0, 3600),
        tip_cooldown=_number(raw, "tip_cooldown_seconds", 15, 0, 3600),
        move_cooldown=_number(move, "cooldown_seconds", 20, 0, 3600),
        move_guest_cooldown=_number(move, "guest_reply_cooldown_seconds", 60, 0, 3600),
        rooms=rooms,
        commands=commands,
    )


# --------------------------------------------------------------------------
# Bot state and helpers
# --------------------------------------------------------------------------


def fill_template(template: str, **values: Any) -> str:
    """Put values into a message template without failing on stray braces."""
    text = template
    for key, value in values.items():
        text = text.replace("{" + key + "}", str(value))
    return text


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

        # Chat output pacing.
        self._last_chat_at = 0.0

        # Cooldowns and small caches.
        self._last_shoutout_at = 0.0
        self._last_say_at = 0.0
        self._user_reply_at: dict[str, float] = {}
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
        greet = self._bare_greeting(text)
        if greet is not None:
            greet_cmd = self.config.command(greet)
            if greet_cmd is not None and not self._rate_limited(user):
                await self._cmd_hello(user, "", greet_cmd)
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
        if cmd.key in RATE_LIMITED_COMMANDS and self._rate_limited(user):
            return
        handler = getattr(self, f"_cmd_{cmd.key}")
        await handler(user, args, cmd)

    # ---- helpers ---------------------------------------------------------

    def _rate_limited(self, user: User) -> bool:
        """True if this user already got a reply from DJ very recently."""
        now = time.monotonic()
        last = self._user_reply_at.get(user.id, 0.0)
        if now - last < self.config.user_cooldown:
            return True
        self._user_reply_at[user.id] = now
        return False

    def _bare_greeting(self, text: str) -> str | None:
        """Match a plain "hi" or "hello" with no prefix, like "hi DJ da Bot"."""
        lowered = " ".join(text.lower().split()).strip("!.,~ ")
        if not lowered:
            return None
        bot_name = " ".join(self.config.bot_name.lower().split())
        if bot_name and lowered.endswith(" " + bot_name):
            lowered = lowered[: -len(bot_name)].strip()
        words = lowered.split()
        if len(words) > 1 and words[-1] == "dj":
            words = words[:-1]
        if len(words) != 1:
            return None
        word = words[0]
        if word in ("hi", "hey"):
            return "hi"
        if word == "hello":
            return "hello"
        return None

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
            self.config.msg("staff_only"),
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
        for text in pack_messages(self.config.msg("help"), public_items):
            await self.say(text)

        if await self.is_designer(user):
            staff_items = [
                self._help_item(key)
                for key in STAFF_COMMANDS
                if self.config.cmd_enabled(key)
            ]
            for text in pack_messages(self.config.msg("help_staff"), staff_items):
                await self.say(text, whisper_to=user.id)

    async def _cmd_rules(self, user: User, args: str, cmd: Command) -> None:
        await self.say(
            self.config.msg("rules_reply", rules=self.config.msg("rules"))
        )

    # ---- greetings: hi and hello -----------------------------------------

    async def _cmd_hi(self, user: User, args: str, cmd: Command) -> None:
        await self._cmd_hello(user, args, cmd)

    async def _cmd_hello(self, user: User, args: str, cmd: Command) -> None:
        await self.say(self.config.msg("hello", name=user.username))

    # ---- room events: welcome and goodbye --------------------------------

    async def on_user_join(self, user: User) -> None:
        """A new person joined the room. Say hello if welcome is turned on."""
        try:
            if not self.config.welcome_enabled:
                return
            api = self.api
            if api is not None and user.id == api.my_id:
                return
            await self.say(self.config.msg("welcome", name=user.username))
        except Exception:
            log.exception("Error while welcoming %s", user.username)

    async def on_user_leave(self, user: User) -> None:
        """A person left the room. Say goodbye if goodbye is turned on."""
        try:
            if not self.config.goodbye_enabled:
                return
            api = self.api
            if api is not None and user.id == api.my_id:
                return
            await self.say(self.config.msg("goodbye", name=user.username))
        except Exception:
            log.exception("Error while saying goodbye to %s", user.username)

    # ---- staff: say ------------------------------------------------------

    async def _cmd_say(self, user: User, args: str, cmd: Command) -> None:
        if not await self.require_designer(user, whisper=True):
            return
        prefix = self.config.prefix
        text = " ".join(args.split())
        if not text:
            await self.say(
                f"Type {prefix}{cmd.name} <text> and I will say it for the room.",
                whisper_to=user.id,
            )
            return
        now = time.monotonic()
        elapsed = now - self._last_say_at
        if elapsed < self.config.say_cooldown:
            wait = int(math.ceil(self.config.say_cooldown - elapsed))
            await self.say(
                f"Easy! Wait {wait}s before the next say.", whisper_to=user.id
            )
            return
        self._last_say_at = now
        await self.say(self.config.msg("say", text=text[:MAX_CHAT_CHARS]))

    # ---- room hopping ----------------------------------------------------

    async def _cmd_move(self, user: User, args: str, cmd: Command) -> None:
        if not await self.is_designer(user):
            now = time.monotonic()
            last = self._guest_move_reply.get(user.id, 0.0)
            if now - last >= self.config.move_guest_cooldown:
                self._guest_move_reply[user.id] = now
                await self.say(
                    self.config.msg("move_guest"),
                    whisper_to=user.id,
                )
            return
        if self._moving:
            await self.say(
                self.config.msg("move_busy"), whisper_to=user.id
            )
            return
        now = time.monotonic()
        elapsed = now - self._last_move_at
        if elapsed < self.config.move_cooldown:
            wait = int(math.ceil(self.config.move_cooldown - elapsed))
            await self.say(
                self.config.msg("move_cooldown", wait=wait), whisper_to=user.id
            )
            return
        wanted = " ".join(args.split())
        if not wanted:
            names = ", ".join(room.name for room in self.config.rooms)
            if not names:
                names = "(no rooms in my list yet)"
            await self.say(
                self.config.msg("move_list", command=cmd.name, rooms=names),
                whisper_to=user.id,
            )
            return
        room = self.config.find_room(wanted)
        if room is None:
            await self.say(self.config.msg("move_no_access", room=wanted))
            return
        api = self.api
        if api is None:
            return
        if room.room_id == api.room_id:
            await self.say(
                self.config.msg("move_already_there", room=room.name),
                whisper_to=user.id,
            )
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
            await self.say(
                self.config.msg("move_arrived", room=room.name)
            )
        else:
            await self.say(
                self.config.msg("move_failed", room=room.name, reason=result.reason)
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
