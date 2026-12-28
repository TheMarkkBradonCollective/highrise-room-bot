"""Offline checks for the room bot command logic.

These tests use a fake Highrise session, so no token or network is needed.
Run from the repo root:  python -m unittest discover -s tests -v
"""

from __future__ import annotations

import asyncio
import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import bot as bot_module  # noqa: E402
from bot import (  # noqa: E402
    Command,
    MoveResult,
    RoomBot,
    User,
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
        self._chat_lock = __import__("asyncio").Lock()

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

    async def test_request_queue_next_and_duplicate(self) -> None:
        await self.bot.on_chat(self.alice, "!request Midnight City")
        await self.bot.on_chat(self.alice, "!request midnight city")
        await self.bot.on_chat(self.bob, "!request Song B")
        await self.bot.on_chat(self.alice, "!queue")
        await self.bot.on_chat(self.bob, "!next")

        self.assertEqual(len(self.bot.queue), 2)
        self.assertIn("Added to the queue (#1): Midnight City", self.chats())
        self.assertIn("Added to the queue (#2): Song B", self.chats())
        self.assertIn("already in the queue", self.whispers())
        self.assertIn("Now playing: nothing set yet", self.chats())
        self.assertIn("Up next (2):", self.chats())
        self.assertIn("1. Midnight City (@Alice)", self.chats())
        self.assertIn("Up next: Midnight City — requested by @Alice", self.chats())

    async def test_queue_overflow_marker(self) -> None:
        for index in range(7):
            await self.bot.on_chat(
                User(id=f"u{index}", username=f"User{index}"), f"!request Song {index}"
            )
        await self.bot.on_chat(self.alice, "!queue")
        self.assertIn("Up next (7):", self.chats())
        self.assertIn("(+2 more)", self.chats())

    async def test_queue_limit(self) -> None:
        self.config.queue_limit = 1
        await self.bot.on_chat(self.alice, "!request First")
        await self.bot.on_chat(self.bob, "!request Second")
        self.assertEqual(len(self.bot.queue), 1)
        self.assertIn("queue is full", self.whispers())

    async def test_nowplaying_and_skip_are_staff_only(self) -> None:
        await self.bot.on_chat(self.alice, "!nowplaying Fake Song")
        self.assertIsNone(self.bot.now_playing)
        self.assertIn("Only room staff", self.chats())

        await self.bot.on_chat(self.owner, "!nowplaying Song A")
        self.assertEqual(self.bot.now_playing, "Song A")
        self.assertIn("NOW PLAYING: Song A", self.chats())

        await self.bot.on_chat(self.alice, "!request Song B")
        await self.bot.on_chat(self.alice, "!skip")
        self.assertEqual(self.bot.now_playing, "Song A")

        await self.bot.on_chat(self.owner, "!skip")
        self.assertEqual(self.bot.now_playing, "Song B")
        self.assertEqual(len(self.bot.queue), 0)
        self.assertIn('skipped "Song A"', self.chats())
        self.assertIn("Now playing: Song B — requested by @Alice", self.chats())

        await self.bot.on_chat(self.owner, "!skip")
        self.assertIsNone(self.bot.now_playing)
        self.assertIn("Queue is empty", self.chats())

    async def test_moderator_privilege_allows_staff_command(self) -> None:
        await self.bot.on_chat(self.alice, "!request Song B")
        await self.bot.on_chat(self.mod, "!clearqueue")
        self.assertEqual(len(self.bot.queue), 0)
        self.assertIn("Queue cleared by @ModMary", self.chats())

    async def test_remove_command(self) -> None:
        await self.bot.on_chat(self.alice, "!request One")
        await self.bot.on_chat(self.bob, "!request Two")
        await self.bot.on_chat(self.owner, "!remove 1")
        self.assertEqual([item.song for item in self.bot.queue], ["Two"])
        self.assertIn('Removed "One"', self.chats())
        await self.bot.on_chat(self.owner, "!remove 9")
        self.assertIn("There is no song #9", self.whispers())

    async def test_vote_skip_passes_and_does_not_fake_audio(self) -> None:
        await self.bot.on_chat(self.owner, "!nowplaying Song A")
        await self.bot.on_chat(self.alice, "!request Song B")

        await self.bot.on_chat(self.alice, "!voteskip")
        self.assertIn('Skip vote for "Song A": 1/2 votes', self.chats())

        await self.bot.on_chat(self.alice, "!voteskip")
        self.assertIn("already voted", self.whispers())

        await self.bot.on_chat(self.bob, "!voteskip")
        self.assertIn("Vote passed", self.chats())
        self.assertIn("DJ, please skip it!", self.chats())
        self.assertIn("Up next: Song B", self.chats())
        # The bot cannot skip real audio, so its own state stays the same.
        self.assertEqual(self.bot.now_playing, "Song A")
        self.assertEqual(len(self.bot.queue), 1)

    async def test_vote_skip_without_song(self) -> None:
        await self.bot.on_chat(self.alice, "!voteskip")
        self.assertIn("nothing to skip", self.whispers())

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

    async def test_help_and_rules(self) -> None:
        await self.bot.on_chat(self.alice, "!help")
        self.assertIn("Commands: !help - show commands", self.chats())
        self.assertNotIn("Staff commands", self.whispers())

        await self.bot.on_chat(self.owner, "!help")
        self.assertIn("Staff commands:", self.whispers())
        self.assertIn("!mute", self.whispers())

        await self.bot.on_chat(self.alice, "!rules")
        self.assertIn("Room rules:", self.chats())

    async def test_rename_disable_and_prefix(self) -> None:
        cfg = copy.deepcopy(self.config)
        cfg.commands["request"] = Command("request", "sr", True)
        cfg.commands["tip"] = Command("tip", "tip", False)
        cfg.commands["queue"] = Command("queue", "q", True)
        cfg.prefix = "?"
        bot = RoomBot(cfg, self.fake)

        await bot.on_chat(self.alice, "?sr Song A")
        self.assertEqual(len(bot.queue), 1)

        await bot.on_chat(self.alice, "!request Song B")
        await bot.on_chat(self.alice, "?request Song B")
        self.assertEqual(len(bot.queue), 1)

        await bot.on_chat(self.alice, "?tip @Bob")
        self.assertEqual(self.fake.reactions, [])

        await bot.on_chat(self.alice, "?q")
        self.assertIn("Up next (1):", self.chats())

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

    def test_config_defaults_and_validation(self) -> None:
        self.assertEqual(self.config.prefix, "!")
        self.assertEqual(self.config.vote_window, 90)
        self.assertIn("markklsstickz", self.config.designers)
        self.assertNotIn("markk", self.config.designers)
        self.assertEqual(self.config.cmd_name("request"), "request")
        self.assertEqual(self.config.bot_name, "DJ")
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

        with self.assertRaises(ValueError):
            import json
            import tempfile

            with tempfile.TemporaryDirectory() as tmp:
                bad = Path(tmp) / "bad.json"
                bad.write_text(json.dumps(["not", "an", "object"]), encoding="utf-8")
                load_config(bad)

    def test_match_trigger(self) -> None:
        self.assertEqual(match_trigger("Aye DJ! Main Room", "Aye DJ!"), "Main Room")
        self.assertEqual(match_trigger("aye dj! main room", "Aye DJ!"), "main room")
        self.assertEqual(match_trigger("Aye DJ!", "Aye DJ!"), "")
        self.assertEqual(match_trigger("Aye DJ main", "Aye DJ!"), "main")
        self.assertEqual(match_trigger("  Aye   DJ!   Main Room ", "Aye DJ!"), "Main Room")
        self.assertIsNone(match_trigger("Aye DJx main", "Aye DJ!"))
        self.assertIsNone(match_trigger("hello Aye DJ!", "Aye DJ!"))
        self.assertIsNone(match_trigger("anything", ""))

    async def test_move_command_follows_to_listed_room_and_keeps_queue(self) -> None:
        await self.bot.on_chat(self.alice, "!request Song A")
        await self.bot.on_chat(self.owner, "Aye DJ! Main Room")
        self.assertEqual(self.fake.moves, ["6acc6256a512af36fd35a968"])
        self.assertEqual(self.fake.room_id, "6acc6256a512af36fd35a968")
        self.assertIn("DJ is here in Main Room!", self.chats())
        self.assertIn("came with me (1 song(s) waiting)", self.chats())
        self.assertEqual([item.song for item in self.bot.queue], ["Song A"])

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
        self.assertIn("My rooms: Main Room", self.whispers())

    async def test_move_already_there(self) -> None:
        self.fake.room_id = "6acc6256a512af36fd35a968"
        await self.bot.on_chat(self.owner, "Aye DJ! Main Room")
        self.assertEqual(self.fake.moves, [])
        self.assertIn("already in Main Room", self.whispers())

    async def test_failed_move_stays_and_says_why(self) -> None:
        self.fake.move_result = MoveResult(
            False, "I do not have designer rights in that room, or its Room ID is wrong."
        )
        await self.bot.on_chat(self.alice, "!request Song A")
        await self.bot.on_chat(self.owner, "Aye DJ! Main Room")
        self.assertEqual(self.fake.room_id, "room-old")
        self.assertIn("I could not move to Main Room.", self.chats())
        self.assertIn("designer rights", self.chats())
        self.assertIn("I stayed here.", self.chats())
        self.assertEqual([item.song for item in self.bot.queue], ["Song A"])
        # The bot keeps working in the old room after a failed move.
        await self.bot.on_chat(self.alice, "!rules")
        self.assertIn("Room rules:", self.chats())

    async def test_move_handles_api_exception_without_crashing(self) -> None:
        async def boom(*args, **kwargs):
            raise RuntimeError("socket exploded")

        self.fake.move_to_room = boom  # type: ignore[method-assign]
        await self.bot.on_chat(self.owner, "Aye DJ! Main Room")
        self.assertIn("I could not move to Main Room.", self.chats())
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
        self.assertIn("DJ is here in Main Room!", self.chats())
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


if __name__ == "__main__":
    unittest.main()
