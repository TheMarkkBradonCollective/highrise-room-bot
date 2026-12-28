"""Offline checks for the room bot command logic.

These tests use a fake Highrise session, so no token or network is needed.
Run from the repo root:  python -m unittest discover -s tests -v
"""

from __future__ import annotations

import asyncio
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import bot as bot_module  # noqa: E402
from bot import (  # noqa: E402
    ALL_COMMANDS,
    DEFAULT_MESSAGES,
    Command,
    MoveResult,
    RoomBot,
    User,
    fill_template,
    load_config,
    match_trigger,
    normalize_room_id,
)


class FakeAPI:
    """Looks like BotAPI, records outgoing calls, and answers room lookups."""

    def __init__(self, users):
        self.my_id = "bot1"
        self.owner_id = "owner"
        self.room_id = "room-old"
        self.room_name = "Old Room"
        self.connected = True
        self.users = list(users)
        self.chats: list[str] = []
        self.whispers: list[tuple[str, str]] = []
        self.reactions: list[tuple[str, str]] = []
        self.moderation: list[tuple[str, str, int | None]] = []
        self.privileges: dict[str, dict] = {}
        self.moves: list[str] = []
        self.move_result: MoveResult | None = None
        self.move_delay = 0.0
        self._chat_lock = asyncio.Lock()

    async def chat(self, message: str) -> None:
        self.chats.append(message)

    async def send_whisper(self, user_id: str, message: str) -> None:
        self.whispers.append((user_id, message))

    async def react(self, reaction: str, target_user_id: str) -> None:
        self.reactions.append((reaction, target_user_id))

    async def get_room_users(self):
        return list(self.users)

    async def get_room_privilege(self, user_id: str) -> dict:
        return self.privileges.get(user_id, {"moderator": False, "designer": False})

    async def moderate_room(self, user_id, action, action_length=None) -> None:
        self.moderation.append((user_id, action, action_length))

    async def move_to_room(self, target_room_id, timeout=30.0) -> MoveResult:
        self.moves.append(target_room_id)
        if self.move_delay:
            await asyncio.sleep(self.move_delay)
        if self.move_result is not None:
            result = self.move_result
        elif target_room_id == self.room_id:
            result = MoveResult(False, "I am already in that room.")
        else:
            result = MoveResult(True)
        if result.ok:
            self.room_id = target_room_id
        return result


class BotTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._old_interval = bot_module.CHAT_MIN_INTERVAL
        bot_module.CHAT_MIN_INTERVAL = 0.0

        self.config = load_config(ROOT / "config.json")
        # Most tests send several commands in a row; rate limit tests turn it on.
        self.config.user_cooldown = 0.0

        self.owner = User(id="owner", username="OwnerMark")
        self.mod = User(id="mod", username="ModMary")
        self.alice = User(id="alice", username="Alice")
        self.bob = User(id="bob", username="Bob")
        self.bot_user = User(id="bot1", username="RoomBot")
        self.users = [self.bot_user, self.owner, self.mod, self.alice, self.bob]

        self.fake = FakeAPI(self.users)
        self.fake.privileges["mod"] = {"moderator": False, "designer": True}

        self.bot = RoomBot(self.config, self.fake)

    async def asyncTearDown(self) -> None:
        bot_module.CHAT_MIN_INTERVAL = self._old_interval

    def chats(self) -> str:
        return " || ".join(self.fake.chats)

    def whispers(self) -> str:
        return " || ".join(text for _, text in self.fake.whispers)

    # ---- help and rules --------------------------------------------------

    async def test_help_and_rules(self) -> None:
        await self.bot.on_chat(self.alice, "!help")
        self.assertIn("DJ da Bot can do: !help - show what I can do", self.chats())
        self.assertIn("!hi - say hi to me", self.chats())
        self.assertIn("!hello - say hello to me", self.chats())
        self.assertNotIn("staff commands", self.whispers())

        await self.bot.on_chat(self.owner, "!help")
        self.assertIn("DJ da Bot staff commands:", self.whispers())
        self.assertIn("!say", self.whispers())
        self.assertIn("Aye DJ! <room name>", self.whispers())
        self.assertIn("!mute", self.whispers())

        await self.bot.on_chat(self.alice, "!rules")
        self.assertIn("DJ da Bot room rules:", self.chats())

    # ---- greetings -------------------------------------------------------

    async def test_hi_and_hello_commands(self) -> None:
        await self.bot.on_chat(self.alice, "!hi")
        self.assertIn(
            "Hey Alice! Good to see you. I am DJ da Bot, the door guy.",
            self.chats(),
        )
        await self.bot.on_chat(self.bob, "!hello")
        self.assertIn("Hey Bob! Good to see you.", self.chats())

    async def test_plain_hi_and_hello_without_prefix(self) -> None:
        await self.bot.on_chat(self.alice, "hi")
        self.assertIn("Hey Alice!", self.chats())
        await self.bot.on_chat(self.bob, "hello DJ!")
        self.assertIn("Hey Bob!", self.chats())
        await self.bot.on_chat(self.mod, "hey dj")
        self.assertIn("Hey ModMary!", self.chats())
        await self.bot.on_chat(self.owner, "hi DJ da Bot!")
        self.assertIn("Hey OwnerMark!", self.chats())
        before = len(self.fake.chats)
        await self.bot.on_chat(self.alice, "hi there everyone")
        self.assertEqual(len(self.fake.chats), before)
        await self.bot.on_chat(self.alice, "just chatting")
        self.assertEqual(len(self.fake.chats), before)

    async def test_rate_limit_stops_one_person_spamming(self) -> None:
        self.config.user_cooldown = 3.0
        await self.bot.on_chat(self.alice, "!hi")
        await self.bot.on_chat(self.alice, "!hello")
        await self.bot.on_chat(self.alice, "hi")
        await self.bot.on_chat(self.alice, "!help")
        self.assertEqual(len(self.fake.chats), 1)
        self.assertEqual(self.fake.whispers, [])
        # Another person is not blocked by Alice's limit.
        await self.bot.on_chat(self.bob, "!hi")
        self.assertEqual(len(self.fake.chats), 2)
        # After the short wait, Alice can talk to DJ again.
        self.config.user_cooldown = 0.05
        self.bot._user_reply_at.clear()
        await self.bot.on_chat(self.alice, "!hi")
        await asyncio.sleep(0.06)
        await self.bot.on_chat(self.alice, "!rules")
        self.assertIn("DJ da Bot room rules:", self.chats())

    async def test_rate_limit_does_not_block_staff_commands(self) -> None:
        self.config.user_cooldown = 60.0
        self.config.say_cooldown = 0.0
        await self.bot.on_chat(self.owner, "!say First")
        await self.bot.on_chat(self.owner, "!say Second")
        self.assertIn("📢 First", self.chats())
        self.assertIn("📢 Second", self.chats())

    async def test_disabled_hi_command(self) -> None:
        self.config.commands["hi"] = Command("hi", "hi", False)
        await self.bot.on_chat(self.alice, "hi")
        await self.bot.on_chat(self.alice, "!hi")
        self.assertEqual(self.fake.chats, [])

    # ---- welcome and goodbye ---------------------------------------------

    async def test_welcome_message_on_join(self) -> None:
        newbie = User(id="new1", username="NewGuy")
        await self.bot.on_user_join(newbie)
        self.assertIn(
            "Welcome to the room, NewGuy! I am DJ da Bot. Have fun and be kind. "
            "Type !help to see what I can do.",
            self.chats(),
        )

    async def test_welcome_skips_the_bot_itself_and_can_be_turned_off(self) -> None:
        await self.bot.on_user_join(self.bot_user)
        self.assertEqual(self.fake.chats, [])
        self.config.welcome_enabled = False
        await self.bot.on_user_join(User(id="new1", username="NewGuy"))
        self.assertEqual(self.fake.chats, [])

    async def test_goodbye_message_on_leave(self) -> None:
        await self.bot.on_user_leave(User(id="old1", username="OldPal"))
        self.assertIn("Bye OldPal! DJ da Bot says thanks for stopping by!", self.chats())

    async def test_goodbye_can_be_turned_off_and_skips_the_bot(self) -> None:
        await self.bot.on_user_leave(self.bot_user)
        self.assertEqual(self.fake.chats, [])
        self.config.goodbye_enabled = False
        await self.bot.on_user_leave(User(id="old1", username="OldPal"))
        self.assertEqual(self.fake.chats, [])

    async def test_welcome_failure_does_not_crash(self) -> None:
        async def boom(*args, **kwargs):
            raise RuntimeError("network down")

        self.fake.chat = boom  # type: ignore[method-assign]
        await self.bot.on_user_join(User(id="new1", username="NewGuy"))
        await self.bot.on_user_leave(User(id="old1", username="OldPal"))

    # ---- staff say -------------------------------------------------------

    async def test_say_is_staff_only_and_has_cooldown(self) -> None:
        await self.bot.on_chat(self.alice, "!say hello all")
        self.assertEqual(self.fake.chats, [])
        self.assertIn("Only room staff can use that command.", self.whispers())

        await self.bot.on_chat(self.owner, "!say Big event at 8!")
        self.assertIn("📢 Big event at 8!", self.chats())

        before = len(self.fake.chats)
        await self.bot.on_chat(self.owner, "!say Again")
        self.assertEqual(len(self.fake.chats), before)
        self.assertIn("Wait", self.whispers())

        self.bot._last_say_at = 0.0
        await self.bot.on_chat(self.owner, "!say Again")
        self.assertIn("📢 Again", self.chats())

        await self.bot.on_chat(self.owner, "!say")
        self.assertIn("Type !say <text>", self.whispers())

    async def test_say_works_for_config_designer_name(self) -> None:
        markk = User(id="markk-id", username="MarkklsStickz")
        await self.bot.on_chat(markk, "!say Hey room")
        self.assertIn("📢 Hey room", self.chats())

    # ---- fun: tips, thanks, shoutouts ------------------------------------

    async def test_tip_thanks_and_tip_event(self) -> None:
        await self.bot.on_chat(self.alice, "!tip @Bob great set")
        self.assertEqual(self.fake.reactions, [("heart", "bob")])
        self.assertIn("@Alice tipped @Bob!", self.chats())
        self.assertIn('"great set"', self.chats())

        await self.bot.on_chat(self.alice, "!thanks Bob again")
        self.assertIn("Easy there", self.whispers())

        await self.bot.on_tip(self.bob, self.bot_user, {"type": "gold", "amount": 5})
        self.assertIn("Thank you @Bob for the 5 gold", self.chats())
        self.assertIn(("heart", "bob"), self.fake.reactions)

        # A gift item is named as a gift, not as gold.
        await self.bot.on_tip(
            self.mod, self.bot_user, {"type": "clothing", "amount": 1, "id": "item1"}
        )
        self.assertIn("Thank you @ModMary for the gift", self.chats())

        # A tip between two players is not announced by the bot.
        before = len(self.fake.chats)
        await self.bot.on_tip(self.alice, self.bob, {"type": "gold", "amount": 1})
        self.assertEqual(len(self.fake.chats), before)

    async def test_tip_unknown_or_self_user(self) -> None:
        await self.bot.on_chat(self.alice, "!tip @Nobody")
        self.assertIn("don't see @Nobody", self.whispers())
        await self.bot.on_chat(self.alice, "!tip @Alice")
        self.assertIn("can't tip yourself", self.whispers())
        self.assertEqual(self.fake.reactions, [])

    async def test_shoutout_staff_and_cooldown(self) -> None:
        await self.bot.on_chat(self.alice, "!shoutout hi")
        self.assertEqual(self.fake.chats, [])
        self.assertIn("Only room staff", self.whispers())

        await self.bot.on_chat(self.owner, "!shoutout Big love to the room")
        self.assertIn("SHOUTOUT from @OwnerMark: Big love to the room", self.chats())

        before = len(self.fake.chats)
        await self.bot.on_chat(self.owner, "!shoutout Again")
        self.assertEqual(len(self.fake.chats), before)
        self.assertIn("Shoutout cooldown", self.whispers())

    # ---- moderation ------------------------------------------------------

    async def test_moderation_commands(self) -> None:
        await self.bot.on_chat(self.alice, "!mute @Bob")
        self.assertEqual(self.fake.moderation, [])
        self.assertIn("Only room staff", self.whispers())

        await self.bot.on_chat(self.owner, "!mute @Bob 5")
        self.assertEqual(self.fake.moderation[-1], ("bob", "mute", 300))
        self.assertIn("@Bob was muted for 5 min", self.chats())

        await self.bot.on_chat(self.owner, "!mute Bob")
        self.assertEqual(self.fake.moderation[-1], ("bob", "mute", 600))

        await self.bot.on_chat(self.owner, "!mute Bob zero")
        self.assertIn("Give minutes as a number", self.whispers())
        await self.bot.on_chat(self.owner, "!mute Bob 9999")
        self.assertIn("Minutes must be between", self.whispers())

        await self.bot.on_chat(self.owner, "!kick alice")
        self.assertEqual(self.fake.moderation[-1], ("alice", "kick", None))
        await self.bot.on_chat(self.owner, "!ban @Alice")
        self.assertEqual(self.fake.moderation[-1], ("alice", "ban", None))

        await self.bot.on_chat(self.owner, "!kick @Nobody")
        self.assertIn("don't see @Nobody", self.whispers())

        before = len(self.fake.moderation)
        await self.bot.on_chat(self.mod, "!kick OwnerMark")
        self.assertEqual(len(self.fake.moderation), before)
        self.assertIn("room staff", self.whispers())

    async def test_moderation_failure_is_reported(self) -> None:
        async def boom(*args, **kwargs):
            raise RuntimeError("not allowed")

        self.fake.moderate_room = boom  # type: ignore[method-assign]
        await self.bot.on_chat(self.owner, "!kick @Bob")
        self.assertIn("could not kick @Bob", self.whispers())

    # ---- music features are gone -----------------------------------------

    async def test_music_commands_are_removed(self) -> None:
        for key in (
            "queue",
            "request",
            "next",
            "voteskip",
            "nowplaying",
            "skip",
            "remove",
            "clearqueue",
        ):
            self.assertNotIn(key, ALL_COMMANDS)
            self.assertNotIn(key, self.config.commands)
        for message in (
            "!request Song A",
            "!queue",
            "!next",
            "!voteskip",
            "!nowplaying Song A",
            "!skip",
            "!remove 1",
            "!clearqueue",
        ):
            await self.bot.on_chat(self.owner, message)
            await self.bot.on_chat(self.alice, message)
        self.assertEqual(self.fake.chats, [])
        self.assertEqual(self.fake.whispers, [])
        joined = " ".join(self.fake.chats).lower()
        self.assertNotIn("now playing", joined)
        self.assertNotIn("queue", joined)

    # ---- config, messages, triggers --------------------------------------

    async def test_rename_disable_and_prefix(self) -> None:
        cfg = copy.deepcopy(self.config)
        cfg.commands["hi"] = Command("hi", "yo", True)
        cfg.commands["tip"] = Command("tip", "tip", False)
        cfg.commands["rules"] = Command("rules", "r", True)
        cfg.prefix = "?"
        bot = RoomBot(cfg, self.fake)

        await bot.on_chat(self.alice, "?yo")
        self.assertIn("Hey Alice!", self.chats())

        await bot.on_chat(self.alice, "!hi")
        self.assertEqual(len(self.fake.chats), 1)

        await bot.on_chat(self.alice, "?tip @Bob")
        self.assertEqual(self.fake.reactions, [])

        await bot.on_chat(self.alice, "?r")
        self.assertIn("DJ da Bot room rules:", self.chats())

    async def test_messages_are_editable_in_config(self) -> None:
        raw = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        raw["messages"]["welcome"] = "Yo {name}, welcome to Markk's place! {bot} says hi."
        raw["messages"]["hello"] = "What's good {name}?"
        raw["messages"]["goodbye"] = "Later {name}!"
        raw["features"]["goodbye"] = False
        raw["rate_limit"]["user_cooldown_seconds"] = 7
        raw["say"]["cooldown_seconds"] = 4
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps(raw), encoding="utf-8")
            cfg = load_config(path)
        self.assertEqual(cfg.user_cooldown, 7.0)
        self.assertEqual(cfg.say_cooldown, 4.0)
        self.assertTrue(cfg.welcome_enabled)
        self.assertFalse(cfg.goodbye_enabled)
        bot = RoomBot(cfg, self.fake)
        await bot.on_user_join(User(id="n1", username="NewGuy"))
        self.assertIn(
            "Yo NewGuy, welcome to Markk's place! DJ da Bot says hi.", self.chats()
        )
        await bot.on_chat(self.alice, "!hi")
        self.assertIn("What's good Alice?", self.chats())
        await bot.on_user_leave(User(id="o1", username="OldPal"))
        self.assertNotIn("Later OldPal!", self.chats())

    def test_fill_template_ignores_stray_braces(self) -> None:
        self.assertEqual(fill_template("Hi {name} {unknown}", name="Sam"), "Hi Sam {unknown}")
        self.assertEqual(fill_template("No placeholders", name="Sam"), "No placeholders")
        self.assertTrue(DEFAULT_MESSAGES["welcome"].startswith("👋"))

    def test_config_defaults_and_validation(self) -> None:
        self.assertEqual(self.config.prefix, "!")
        self.assertIn("markklsstickz", self.config.designers)
        self.assertNotIn("markk", self.config.designers)
        self.assertEqual(self.config.cmd_name("hi"), "hi")
        self.assertEqual(self.config.cmd_name("hello"), "hello")
        self.assertEqual(self.config.bot_name, "DJ da Bot")
        main = self.config.find_room("Main Room")
        self.assertIsNotNone(main)
        self.assertEqual(main.room_id, "6acc6256a512af36fd35a968")
        self.assertEqual(self.config.find_room("main  room"), main)
        self.assertEqual(self.config.find_room("mainroom"), main)
        self.assertEqual(self.config.find_room("6acc6256a512af36fd35a968"), main)
        self.assertIsNone(self.config.find_room("Nowhere"))
        self.assertEqual(self.config.commands["move"].name, "Aye DJ!")
        self.assertTrue(self.config.commands["move"].enabled)
        self.assertEqual(self.config.move_cooldown, 20)
        self.assertEqual(self.config.move_guest_cooldown, 60)
        fresh = load_config(ROOT / "config.json")
        self.assertTrue(fresh.welcome_enabled)
        self.assertTrue(fresh.goodbye_enabled)
        self.assertEqual(fresh.user_cooldown, 3)
        self.assertEqual(fresh.say_cooldown, 10)
        self.assertEqual(
            self.config.msg("hello", name="Sam"),
            DEFAULT_MESSAGES["hello"].replace("{name}", "Sam")
            .replace("{prefix}", "!")
            .replace("{bot}", "DJ da Bot"),
        )

        with self.assertRaises(ValueError):
            with tempfile.TemporaryDirectory() as tmp:
                bad = Path(tmp) / "bad.json"
                bad.write_text(json.dumps(["not", "an", "object"]), encoding="utf-8")
                load_config(bad)

    def test_normalize_room_id(self) -> None:
        self.assertEqual(
            normalize_room_id("https://highrise.game/room/641b78a7ad0857b5099f55b6"),
            "641b78a7ad0857b5099f55b6",
        )
        self.assertEqual(
            normalize_room_id("https://highrise.game/room/641b78a7ad0857b5099f55b6?ref=share"),
            "641b78a7ad0857b5099f55b6",
        )
        self.assertEqual(
            normalize_room_id(" 641b78a7ad0857b5099f55b6 "),
            "641b78a7ad0857b5099f55b6",
        )

    def test_match_trigger(self) -> None:
        self.assertEqual(match_trigger("Aye DJ! Main Room", "Aye DJ!"), "Main Room")
        self.assertEqual(match_trigger("aye dj! main room", "Aye DJ!"), "main room")
        self.assertEqual(match_trigger("Aye DJ!", "Aye DJ!"), "")
        self.assertEqual(match_trigger("Aye DJ main", "Aye DJ!"), "main")
        self.assertEqual(match_trigger("  Aye   DJ!   Main Room ", "Aye DJ!"), "Main Room")
        self.assertIsNone(match_trigger("Aye DJx main", "Aye DJ!"))
        self.assertIsNone(match_trigger("hello Aye DJ!", "Aye DJ!"))
        self.assertIsNone(match_trigger("anything", ""))

    # ---- room hopping ----------------------------------------------------

    async def test_move_command_follows_to_listed_room(self) -> None:
        await self.bot.on_chat(self.owner, "Aye DJ! Main Room")
        self.assertEqual(self.fake.moves, ["6acc6256a512af36fd35a968"])
        self.assertEqual(self.fake.room_id, "6acc6256a512af36fd35a968")
        self.assertIn(
            "Aye! DJ da Bot is here in Main Room! Type !help to see my commands.",
            self.chats(),
        )

    async def test_move_command_matches_by_id_and_ignores_case(self) -> None:
        await self.bot.on_chat(self.owner, "aye dj! main room")
        self.assertEqual(self.fake.moves, ["6acc6256a512af36fd35a968"])
        self.fake.room_id = "room-old"
        self.bot._last_move_at = 0.0
        await self.bot.on_chat(self.owner, "Aye DJ 6acc6256a512af36fd35a968")
        self.assertEqual(len(self.fake.moves), 2)

    async def test_move_command_staff_only_with_guest_cooldown(self) -> None:
        await self.bot.on_chat(self.alice, "Aye DJ! Main Room")
        self.assertEqual(self.fake.moves, [])
        self.assertIn("Only the room owner or staff", self.whispers())
        self.assertEqual(self.fake.chats, [])
        before = len(self.fake.whispers)
        await self.bot.on_chat(self.alice, "Aye DJ! Main Room")
        self.assertEqual(len(self.fake.whispers), before)
        # A different guest gets their own one-time private note.
        await self.bot.on_chat(self.bob, "Aye DJ! Main Room")
        self.assertEqual(len(self.fake.whispers), before + 1)
        self.assertEqual(self.fake.moves, [])

    async def test_move_command_works_for_config_designer_name(self) -> None:
        markk = User(id="markk-id", username="MarkklsStickz")
        await self.bot.on_chat(markk, "Aye DJ! Main Room")
        self.assertEqual(self.fake.moves, ["6acc6256a512af36fd35a968"])

    async def test_move_unknown_room_and_missing_name(self) -> None:
        await self.bot.on_chat(self.owner, "Aye DJ! Nowhere Land")
        self.assertIn('I do not have access to "Nowhere Land"', self.chats())
        self.assertEqual(self.fake.moves, [])
        await self.bot.on_chat(self.owner, "Aye DJ!")
        self.assertIn("DJ da Bot can go to: Main Room", self.whispers())

    async def test_move_already_there(self) -> None:
        self.fake.room_id = "6acc6256a512af36fd35a968"
        await self.bot.on_chat(self.owner, "Aye DJ! Main Room")
        self.assertEqual(self.fake.moves, [])
        self.assertIn("already in Main Room", self.whispers())

    async def test_failed_move_stays_and_says_why(self) -> None:
        self.fake.move_result = MoveResult(
            False, "I do not have designer rights in that room, or its Room ID is wrong."
        )
        await self.bot.on_chat(self.owner, "Aye DJ! Main Room")
        self.assertEqual(self.fake.room_id, "room-old")
        self.assertIn("DJ da Bot could not move to Main Room.", self.chats())
        self.assertIn("designer rights", self.chats())
        self.assertIn("I stayed here.", self.chats())
        # The bot keeps working in the old room after a failed move.
        await self.bot.on_chat(self.alice, "!rules")
        self.assertIn("DJ da Bot room rules:", self.chats())

    async def test_move_handles_api_exception_without_crashing(self) -> None:
        async def boom(*args, **kwargs):
            raise RuntimeError("socket exploded")

        self.fake.move_to_room = boom  # type: ignore[method-assign]
        await self.bot.on_chat(self.owner, "Aye DJ! Main Room")
        self.assertIn("DJ da Bot could not move to Main Room.", self.chats())
        self.assertIn("I stayed here.", self.chats())
        self.assertFalse(self.bot._moving)

    async def test_move_cooldown_and_busy_flag(self) -> None:
        self.fake.move_delay = 0.05
        first = asyncio.create_task(self.bot.on_chat(self.owner, "Aye DJ! Main Room"))
        await asyncio.sleep(0.01)
        await self.bot.on_chat(self.mod, "Aye DJ! Main Room")
        self.assertIn("already moving", self.whispers())
        await first
        self.assertEqual(len(self.fake.moves), 1)
        self.assertIn("DJ da Bot is here in Main Room!", self.chats())
        await self.bot.on_chat(self.owner, "Aye DJ! Main Room")
        self.assertEqual(len(self.fake.moves), 1)
        self.assertIn("Wait", self.whispers())

    async def test_move_command_rename_and_disable(self) -> None:
        cfg = copy.deepcopy(self.config)
        cfg.commands["move"] = Command("move", "Yo DJ", True)
        bot = RoomBot(cfg, self.fake)
        await bot.on_chat(self.owner, "Aye DJ! Main Room")
        self.assertEqual(self.fake.moves, [])
        await bot.on_chat(self.owner, "Yo DJ Main Room")
        self.assertEqual(self.fake.moves, ["6acc6256a512af36fd35a968"])

        cfg2 = copy.deepcopy(self.config)
        cfg2.commands["move"] = Command("move", "Aye DJ!", False)
        fake2 = FakeAPI(self.users)
        bot2 = RoomBot(cfg2, fake2)
        await bot2.on_chat(self.owner, "Aye DJ! Main Room")
        self.assertEqual(fake2.moves, [])

    # ---- safety ----------------------------------------------------------

    async def test_ignored_messages_and_errors(self) -> None:
        before = (len(self.fake.chats), len(self.fake.whispers))
        await self.bot.on_chat(self.alice, "just chatting")
        await self.bot.on_chat(self.alice, "!")
        await self.bot.on_chat(self.alice, "!unknowncommand")
        self.assertEqual((len(self.fake.chats), len(self.fake.whispers)), before)

        # A failing Highrise call is reported, but it does not raise.
        async def boom(*args, **kwargs):
            raise RuntimeError("network down")

        self.fake.chat = boom  # type: ignore[method-assign]
        await self.bot.on_chat(self.alice, "!rules")

    async def test_chat_rate_limit_and_length(self) -> None:
        bot_module.CHAT_MIN_INTERVAL = 0.05
        await self.bot.say("x" * 500)
        self.assertEqual(len(self.fake.chats[-1]), 200)
        await self.bot.say("second")
        self.assertEqual(len(self.fake.chats), 2)

    async def test_room_bot_handles_unexpected_error(self) -> None:
        self.bot.handle_chat = None  # type: ignore[assignment]
        await self.bot.on_chat(self.alice, "!help")  # must not raise


if __name__ == "__main__":
    unittest.main()
