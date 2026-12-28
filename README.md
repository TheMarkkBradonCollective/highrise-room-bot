# Highrise Room Bot — DJ da Bot, the Door Guy

A friendly door-man bot for Markk's rooms in **Highrise**. The bot is called **DJ da Bot** (its Highrise bot name is StickzDJBot). It joins a room as its own avatar, welcomes people, says goodbye when they leave, answers simple commands, helps with light moderation, and moves between Markk's rooms when Markk (or room staff) calls it.

It uses only the official Highrise Bot API (over a secure WebSocket).

## What DJ da Bot can do

- **Welcome new people:** when someone joins the room, DJ da Bot posts a friendly greeting with their name.
- **Say goodbye:** when someone leaves, DJ da Bot posts a short friendly goodbye with their name.
- **Room commands:** `!help`, `!hi`, `!hello`, `!rules`, plus `!tip` / `!thanks` cheers with a heart reaction. People can also just type `hi` or `hello` (or `hi DJ da Bot`) with no prefix.
- **Staff announcements:** room staff can type `!say <text>` and DJ da Bot says it out loud for the room.
- **Room hopping:** staff say `Aye DJ! <room name>` and DJ da Bot moves to another of Markk's rooms.
- **Moderation:** room staff can mute, kick, and ban users, and send `!shoutout <message>`.
- **Easy to change:** every command and every message can be renamed, edited, or turned off in one small file, `config.json`.

## What DJ da Bot cannot do (read this)

The official Highrise Bot API has **no music control**. DJ da Bot cannot play songs, queue songs, stream audio, or press skip in a music player. DJ da Bot does not do any music features. A human DJ plays songs in the room's own music player.

The bot can also be in only **one room at a time**. "Aye DJ!" moves it; it does not clone itself everywhere.

## What you need

- A Highrise account that can create bots. Not every account can. Highrise decides this; support cannot turn it on by hand.
- Your bot's **API token** (from the Highrise Creator Dashboard).
- Your **starting room ID** (from the room's share link). This one goes in `.env`.
- A **room list** in `config.json` with every room DJ da Bot may move to.
- The bot added to each room in the dashboard **and** designer rights in each room in the game.
- A computer or server that **stays on**. The bot must stay running to stay in the room. If the computer sleeps or the window closes, the bot leaves the room.

## Setup (about 5 minutes)

### Step 1: Make the bot and get the token

1. On your phone or computer, open <https://create.highrise.game> and log in.
2. Open **Dashboard**, then **Bots & API Keys**.
3. Tap **Create Bot**, give your bot a name (for example StickzDJBot), read the notice, and confirm.
4. Open the new bot and tap **Generate API Token**.
5. Copy the token somewhere safe. **Keep it private.** Anyone with the token can control your bot.

### Step 2: Get your Room ID

1. Open Highrise and go to your room.
2. Open the room info panel (top right).
3. Tap **Share this Room**, then copy the link.
4. The Room ID is the last part of the link, after the last `/`.
   Example: `https://highrise.game/room/641b78a7ad0857b5099f55b6` → Room ID is `641b78a7ad0857b5099f55b6`.

Your main room (`6acc6256a512af36fd35a968`) is already in the room list in `config.json`.

### Step 3: Add StickzDJBot to each room and give it designer rights

DJ da Bot must be added to the room and be a designer there to join it. Do this for **every room** in your list:

1. Open <https://create.highrise.game/dashboard/my-rooms> and log in.
2. Open the room and add your bot (StickzDJBot) to that room.
3. In the Highrise game, go to that room and open the room info panel (top right).
4. Tap the room name at the top, then **Edit Room**.
5. Tap **Moderation & Design**.
6. Tap **Add user** and pick your bot.
7. Tap **Make Designer**.

If you skip this, DJ da Bot cannot enter that room. `Aye DJ!` to that room will fail and DJ da Bot will stay in the room it was already in.

### Step 4: Run the bot

Do this on a computer with **Python 3.10 or newer** installed. (Android cannot keep the bot running by itself. Use a computer, or a small server that stays on.)

1. Download this repo as a ZIP (**Code → Download ZIP**) and unzip it. Or use `git clone`.
2. Open a terminal in that folder.
3. Install the needed packages:

   ```bash
   pip install -r requirements.txt
   ```

4. Copy `.env.example` to a new file named `.env` (same folder). On Windows: `copy .env.example .env`. On Mac/Linux: `cp .env.example .env`.
5. Open `.env` in any text editor and fill in your two values:

   ```env
   HIGHRISE_API_TOKEN=your token here
   HIGHRISE_ROOM_ID=your room id or share link here
   ```

   `HIGHRISE_ROOM_ID` is the room where DJ da Bot starts (usually your main room). Do **not** add quotes. Do **not** share this file. It is already in `.gitignore`, so git will not upload it.

6. Start the bot:

   ```bash
   python bot.py
   ```

7. Keep the window open. You should see "Joined room ..." and your bot avatar in the room.

**Reconnect:** if the connection drops, the bot reconnects by itself to its current room, with a short growing wait between tries.

## Commands

The default prefix is `!`. You can change the prefix and every command name in `config.json`. The move command (`Aye DJ!`) uses its name as the whole phrase, with no prefix.

| Command | Who | What it does |
| --- | --- | --- |
| `!help` | Everyone | Lists what DJ da Bot can do. Staff also get the staff list in a whisper. |
| `!hi` or `hi` | Everyone | DJ da Bot says hi back. `!hello`, `hello`, `hey`, `hi DJ da Bot` also work. |
| `!hello` | Everyone | Same as `!hi`. |
| `!rules` | Everyone | Shows the room rules from `config.json`. |
| `!tip <@user> [reason]` | Everyone | Sends a tip cheer and a heart reaction. |
| `!thanks <@user> [reason]` | Everyone | Sends a thanks cheer and a heart reaction. |
| `!say <text>` | Staff | DJ da Bot says your text out loud for the room. |
| `Aye DJ! <room name>` | Staff | Moves DJ da Bot to that room from the list in `config.json`. |
| `!shoutout <message>` | Staff | Sends a room shoutout (has a cooldown). |
| `!mute <@user> [minutes]` | Staff | Mutes a user. Default is 10 minutes. |
| `!kick <@user>` | Staff | Kicks a user from the room. |
| `!ban <@user>` | Staff | Bans a user from the room. |

**Who is staff?** The room owner, room designers, room moderators, and any Highrise username listed under `"designers"` in `config.json` (currently `MarkklsStickz`). Names are not case-sensitive. The bot never mutes, kicks, or bans the room owner or listed designers. Staff can also move DJ da Bot and use `!say`.

The bot also says thank you with a heart reaction when someone tips the bot with Highrise gold. Tipping the bot is optional and sends gold to the bot's own wallet.

**Spam protection:** each person gets only one reply from DJ da Bot's public commands (`!help`, `!hi`, `!hello`, `!rules`, `!tip`, `!thanks`) every 3 seconds. Change this with `"user_cooldown_seconds"` under `"rate_limit"`. `!say` has its own 10-second cooldown for staff. The bot also sends at most about one chat message per second, as the Highrise API asks.

## Welcome and goodbye messages

DJ da Bot listens for the real Highrise join and leave events (`UserJoinedEvent` and `UserLeftEvent`).

- When someone joins, DJ da Bot posts the `"welcome"` message from `config.json` with their name filled in at `{name}`.
- When someone leaves, DJ da Bot posts the `"goodbye"` message with their name filled in.
- DJ da Bot never welcomes or says goodbye to itself.
- If a join or leave event has no user data, DJ da Bot ignores it and keeps going.
- Turn welcome off with `"features": { "welcome": false }`, and goodbye off with `"goodbye": false`.

## Edit the messages in `config.json`

All the words DJ da Bot says are in the `"messages"` block of `config.json`. Change any text and restart the bot (`python bot.py`). You can use these placeholders inside a message:

- `{name}` — the person's Highrise username
- `{bot}` — the bot name (`DJ da Bot`)
- `{prefix}` — the command prefix (`!`)
- `{room}` — the room name (move messages)
- `{command}` — the move command name (move messages)
- `{text}` — the staff `!say` text
- `{reason}` — why a move failed
- `{wait}` — seconds left on a cooldown
- `{rooms}` — the list of room names

Example: change `"hello"` to `"Yo {name}, DJ da Bot in the house!"` and `!hi` will say that. If you leave a message out, DJ da Bot uses the built-in default. Unknown placeholders are left as they are; they do not crash the bot.

## Room hopping: "Aye DJ!"

To move DJ da Bot to another of your rooms, type this in the room where DJ da Bot currently is:

```
Aye DJ! Main Room
```

Use the room name exactly as it is in the `"rooms"` list in `config.json`. Case does not matter. You can also use the room ID instead of the name. If you only type `Aye DJ!`, DJ da Bot whispers you the list of rooms.

**For you and your staff:**

- Only the room owner, room moderators, room designers, and names in `"designers"` in `config.json` (currently `MarkklsStickz`) can move DJ da Bot.
- After each move, staff must wait 20 seconds before the next move. Change this with `"cooldown_seconds"` under `"move"`.
- DJ da Bot blocks a second move while one is already running.
- If the room name is not in the list, DJ da Bot says it does not have access there and stays put.
- If the room is in the list but the move fails, DJ da Bot goes back to the old room, says why in plain words, and keeps working.
- DJ da Bot leaves the old room as soon as the move starts. It announces its arrival in the new room.
- DJ da Bot stays in the new room until you move it again or restart `python bot.py` (a restart puts it back in `HIGHRISE_ROOM_ID`).

**For guests:**

- Guests cannot move DJ da Bot. If a guest types `Aye DJ! ...`, DJ da Bot sends one private note ("Only the room owner or staff can move me...") and ignores that guest's tries for 60 seconds. Change this with `"guest_reply_cooldown_seconds"` under `"move"`.

### Add a room to DJ da Bot's list

1. Get the room ID from that room's share link (same as Step 2 above).
2. Open `config.json` in any text editor.
3. Add the room under `"rooms"`. Keep the commas right:

   ```json
   "rooms": [
     { "name": "Main Room", "id": "6acc6256a512af36fd35a968" },
     { "name": "Party Room", "id": "PUT_THE_ROOM_ID_HERE" }
   ],
   ```

4. Save the file and restart the bot (`python bot.py`).
5. Test it in the game: go to DJ da Bot's room and type `Aye DJ! Party Room`.

Room IDs in `config.json` are not secret. Keep only the **token** and the **starting room ID** in `.env`.

## Change other settings in `config.json`

Open `config.json` in any text editor (also works on your phone with a text editor app). Then restart the bot.

- **Rename a command:** change its `"name"`. Example: `"hi": { "enabled": true, "name": "yo" }` makes `!yo` work. For the move command, `"name"` is the whole phrase: `"move": { "enabled": true, "name": "Aye DJ!" }`. Change it to `"Yo DJ da Bot"` and guests say `Yo DJ da Bot Main Room`.
- **Turn a command off:** set `"enabled": false`. Example: `"say": { "enabled": false, "name": "say" }`.
- **Turn welcome or goodbye off:** set `"welcome": false` or `"goodbye": false` under `"features"`.
- **Change the prefix:** change `"prefix"`, for example from `"!"` to `"?"`.
- **Bot name in messages:** change `"bot_name"`, for example from `"DJ da Bot"` to `"DJ da Bot Stickz"`.
- **Rooms for "Aye DJ!":** edit the `"rooms"` list (a `"name"` and an `"id"` for each room).
- **Move limits:** under `"move"`, `"cooldown_seconds"` is the wait for staff between moves, and `"guest_reply_cooldown_seconds"` is how long DJ da Bot stays quiet to a guest after one private reply.
- **Say limit:** under `"say"`, `"cooldown_seconds"` is the wait between staff `!say` announcements.
- **Spam limit:** under `"rate_limit"`, `"user_cooldown_seconds"` is the wait before the same person gets another public reply from DJ da Bot.
- **Add staff names:** add Highrise usernames to `"designers"`, for example `["MarkklsStickz", "BestFriend"]`.
- **Change room rules:** edit `"messages"` → `"rules"`.
- **Cooldowns:** `"shoutout_cooldown_seconds"` and `"tip_cooldown_seconds"`.

Keep the JSON valid: every line needs its comma, except the last one in a block. Restart the bot after every change.

## Files in this repo

| File | What it is |
| --- | --- |
| `bot.py` | The bot: welcome/goodbye, commands, staff say, moderation, room hopping. |
| `highrise_api.py` | The connection to Highrise: WebSocket, reconnects, room moves. |
| `config.json` | Messages, command names, on/off switches, rules, staff names, room list, limits. |
| `.env.example` | Template for your secret values. Copy it to `.env`. |
| `.gitignore` | Keeps `.env` out of git. |
| `requirements.txt` | Packages to install. |
| `tests/test_bot.py` | Offline checks of the command and event logic (no token needed). |
| `tests/test_connection.py` | Offline checks of the WebSocket connection, events, reconnect, and room move logic. |

Technical note: this bot uses the official Bot API WebSocket protocol directly (the same messages the official Python SDK sends), in `highrise_api.py`. The official SDK pins an old `pendulum` package that fails to install on Python 3.10 and newer, so the bot uses `aiohttp` and `python-dotenv` only. That makes setup simple on Windows, Mac, and Linux.

## Troubleshooting

- **"Missing HIGHRISE_API_TOKEN or HIGHRISE_ROOM_ID"**: the `.env` file is missing, empty, or in the wrong folder. It must sit next to `bot.py`. Real environment variables with the same names also work.
- **Bot connects, then leaves right away**: check the room ID, check the token, and make sure the bot has **designer** rights in that room. Regenerate the token if you think it leaked.
- **No welcome or goodbye messages**: check `"features"` in `config.json` (both must be `true`), then restart the bot.
- **`Aye DJ!` does nothing**: check that the room name matches the `"rooms"` list, that the `"move"` command is enabled, and that you are the room owner or staff.
- **DJ da Bot says it has no access to that room**: add that room to the `"rooms"` list in `config.json`, then restart the bot.
- **DJ da Bot could not move and stayed**: give the bot designer rights in the target room and add it to that room at <https://create.highrise.game/dashboard/my-rooms>. Check the Room ID too.
- **Nobody can move DJ da Bot for a few seconds**: staff move cooldown is on (20 seconds by default). Wait and try again.
- **"Could not read config.json"**: a comma or quote is wrong in `config.json`. Fix it and start again.
- **Nothing happens on a command**: check `config.json` for that command's `"name"` and `"enabled"`, check the prefix, and remember the 3-second spam limit per person.
- **Bot cannot create**: Highrise limits who can create bots. Keep your account in good standing and try again later, or ask in the Highrise Discord.

## Rules and safety

- Uses only the official Highrise Bot API. No account automation, no spam, no exploiting.
- Chat is paced to about one message per second, and commands have cooldowns, to respect the API rate limits.
- Guests cannot move the bot or use `!say`. Only the room owner and staff can.
- The bot owner is responsible for what the bot does. Follow the Highrise Community Guidelines.
- Never commit `.env` or share your token. If a token leaks, regenerate it in the dashboard.

Run the offline checks (no token needed): `python -m unittest discover -s tests -v`

Official docs: [Highrise Bots Overview](https://create.highrise.game/learn/bots/overview) · [Creating a Bot](https://create.highrise.game/learn/bots/guides/creating-a-bot) · [Bot API](https://create.highrise.game/learn/bots/api/overview) · [Help: What is a Highrise bot?](https://support.highrise.game/en/articles/17758777-what-is-a-highrise-bot-and-how-do-i-make-one)
