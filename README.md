# Highrise Room Bot

A friendly bot for Markk's rooms in **Highrise**. The bot is called **DJ** (its Highrise bot name is StickzDJBot). It joins a room as its own avatar and helps with DJ song requests, room fun, simple moderation, and room hopping.

It uses only the official Highrise Bot API (over a secure WebSocket).

## What the bot can do

- **DJ helper:** takes song requests in chat, keeps the queue, announces "now playing", shows what is next, and runs a room vote skip.
- **Room hopping:** say `Aye DJ! <room name>` and DJ moves to another of your rooms. The song queue comes along.
- **Room fun:** `!help`, `!queue`, `!rules`, shoutouts, and tip / thanks cheers with a heart reaction.
- **Moderation:** room staff can mute, kick, and ban users.
- **Easy to change:** every command can be renamed or turned off in one small file, `config.json`.

## What the bot cannot do (read this)

The official Highrise Bot API has **no music control**. It cannot play songs, stream audio, or press skip in a music player. The bot does not fake it.

So the DJ workflow is simple:

1. A human DJ plays the songs in the room's own music player.
2. The DJ types `!nowplaying <song>` so the bot announces it.
3. Guests type `!request <song>` to join the queue.
4. When a song ends, the DJ skips it in the player and types `!skip`. The bot announces the next song from the queue.
5. If the room votes with `!voteskip` and the vote passes, the bot tells the DJ to skip. The DJ still presses skip in the player.

The bot can also be in only **one room at a time**. "Aye DJ!" moves it; it does not clone itself everywhere.

## What you need

- A Highrise account that can create bots. Not every account can. Highrise decides this; support cannot turn it on by hand.
- Your bot's **API token** (from the Highrise Creator Dashboard).
- Your **starting room ID** (from the room's share link). This one goes in `.env`.
- A **room list** in `config.json` with every room DJ may move to.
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

### Step 3: Give the bot designer rights in your room

The bot must be a designer in the room to join.

1. Go to your room and open the room info panel (top right).
2. Tap the room name at the top, then **Edit Room**.
3. Tap **Moderation & Design**.
4. Tap **Add user** and pick your bot.
5. Tap **Make Designer**.

Do this in **every room** DJ should be able to enter. See "Room hopping" below.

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

   `HIGHRISE_ROOM_ID` is the room where DJ starts (usually your main room). Do **not** add quotes. Do **not** share this file. It is already in `.gitignore`, so git will not upload it.

6. Start the bot:

   ```bash
   python bot.py
   ```

7. Keep the window open. You should see "Joined room ..." and your bot avatar in the room.

**Reconnect:** if the connection drops, the bot reconnects by itself to its current room, with a short growing wait between tries. Your queue is kept while the same bot window stays open.

## Room hopping: "Aye DJ!"

To move DJ to another of your rooms, type this in the room where DJ currently is:

```
Aye DJ! Main Room
```

Use the room name exactly as it is in the `"rooms"` list in `config.json`. Case does not matter. You can also use the room ID instead of the name. If you only type `Aye DJ!`, DJ whispers you the list of rooms.

**For you and your staff:**

- Only the room owner, room moderators, room designers, and names in `"designers"` in `config.json` (currently `MarkklsStickz`) can move DJ.
- After each move, staff must wait 20 seconds before the next move. You can change this with `"cooldown_seconds"` under `"move"` in `config.json`.
- DJ also blocks a second move while one is already running ("a flag").
- If the room name is not in the list, DJ says it does not have access there and stays put.
- If the room is in the list but the move fails, DJ goes back to the old room, says why in plain words, and keeps working.
- The song queue comes with DJ to the new room.
- DJ leaves the old room as soon as the move starts. It announces its arrival in the new room.
- DJ stays in the new room until you move it again or restart `python bot.py` (a restart puts it back in `HIGHRISE_ROOM_ID`).

**For guests:**

- Guests cannot move DJ. If a guest types `Aye DJ! ...`, DJ sends one private note ("Only the room owner or staff can move me...") and ignores that guest's tries for 60 seconds. Change this with `"guest_reply_cooldown_seconds"` under `"move"`.

### Add a room to DJ's list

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
5. Test it in the game: go to DJ's room and type `Aye DJ! Party Room`.

Room IDs in `config.json` are not secret. Keep only the **token** and the **starting room ID** in `.env`.

### Give DJ designer rights in each room

DJ needs designer rights in a room to enter it. For every room in your list:

1. Open <https://create.highrise.game/dashboard/my-rooms> and log in.
2. Open the room and add your bot (StickzDJBot) to that room.
3. In the Highrise game, go to that room and open the room info panel (top right).
4. Tap the room name at the top, then **Edit Room**.
5. Tap **Moderation & Design** → **Add user** → pick your bot → **Make Designer**.

If you skip this, `Aye DJ!` will not work for that room. DJ will say it does not have designer rights there, or that the Room ID is wrong, and it will stay in the room it was already in.

## Commands

The default prefix is `!`. You can change the prefix and every command name in `config.json`. The move command (`Aye DJ!`) uses its name as the whole phrase, with no prefix.

| Command | Who | What it does |
| --- | --- | --- |
| `!help` | Everyone | Shows the commands. Staff also get the staff list in a whisper. |
| `!queue` | Everyone | Shows now playing and what is up next. |
| `!request <song>` | Everyone | Adds a song to the queue. |
| `!next` | Everyone | Shows the next song in the queue. |
| `!voteskip` | Everyone | Starts or joins a vote to skip the current song. |
| `!tip <@user> [reason]` | Everyone | Sends a tip cheer and a heart reaction. |
| `!thanks <@user> [reason]` | Everyone | Sends a thanks cheer and a heart reaction. |
| `!rules` | Everyone | Shows the room rules from `config.json`. |
| `!nowplaying <song>` | Staff | Sets and announces what is playing now. |
| `!skip` | Staff | Finishes this song on the bot's list and announces the next queued song. |
| `!remove <number>` | Staff | Removes song number N from the queue. |
| `!clearqueue` | Staff | Empties the queue. |
| `Aye DJ! <room name>` | Staff | Moves DJ to that room from the list in `config.json`. The queue comes along. |
| `!shoutout <message>` | Staff | Sends a room shoutout (has a cooldown). |
| `!mute <@user> [minutes]` | Staff | Mutes a user. Default is 10 minutes. |
| `!kick <@user>` | Staff | Kicks a user from the room. |
| `!ban <@user>` | Staff | Bans a user from the room. |

**Who is staff?** The room owner, room designers, room moderators, and any Highrise username listed under `"designers"` in `config.json` (currently `MarkklsStickz`). Names are not case-sensitive. The bot never mutes, kicks, or bans the room owner or listed designers. Staff can also move the bot.

The bot also says thank you with a heart reaction when someone tips the bot with Highrise gold. Tipping the bot is optional and sends gold to the bot's own wallet.

## Change settings in `config.json`

Open `config.json` in any text editor (also works on your phone with a text editor app). Then restart the bot.

- **Rename a command:** change its `"name"`. Example: `"request": { "enabled": true, "name": "sr" }` makes the command `!sr <song>`. For the move command, `"name"` is the whole phrase: `"move": { "enabled": true, "name": "Aye DJ!" }`. Change it to `"Yo DJ"` and guests say `Yo DJ Main Room`.
- **Turn a command off:** set `"enabled": false`. Example: `"move": { "enabled": false, "name": "Aye DJ!" }`.
- **Change the prefix:** change `"prefix"`, for example from `"!"` to `"?"`.
- **Bot name in messages:** change `"bot_name"`, for example from `"DJ"` to `"DJ Stickz"`.
- **Rooms for "Aye DJ!":** edit the `"rooms"` list (a `"name"` and an `"id"` for each room).
- **Move limits:** under `"move"`, `"cooldown_seconds"` is the wait for staff between moves, and `"guest_reply_cooldown_seconds"` is how long DJ stays quiet to a guest after one private reply.
- **Add staff names:** add Highrise usernames to `"designers"`, for example `["MarkklsStickz", "BestFriend"]`.
- **Change room rules:** edit `"messages"` → `"rules"`.
- **Vote skip:** `"min_votes"` is the smallest number of votes needed, `"percent"` is the share of people in the room needed, and `"window_seconds"` is how long a vote stays open.
- **Queue size:** change `"queue_limit"` (max songs in the queue).
- **Cooldowns:** `"shoutout_cooldown_seconds"` and `"tip_cooldown_seconds"`.

Keep the JSON valid: every line needs its comma, except the last one in a block. Restart the bot after every change.

## Files in this repo

| File | What it is |
| --- | --- |
| `bot.py` | The bot: commands, DJ queue, room hopping, moderation, reconnects. |
| `config.json` | Command names, on/off switches, rules, staff names, room list, vote skip and move settings. |
| `.env.example` | Template for your secret values. Copy it to `.env`. |
| `.gitignore` | Keeps `.env` out of git. |
| `requirements.txt` | Packages to install. |
| `tests/test_bot.py` | Offline checks of the command logic (no token needed). |
| `tests/test_connection.py` | Offline checks of the WebSocket connection, reconnect, and room move logic. |

Technical note: this bot uses the official Bot API WebSocket protocol directly (the same messages the official Python SDK sends). The official SDK pins an old `pendulum` package that fails to install on Python 3.10 and newer, so the bot uses `aiohttp` and `python-dotenv` only. That makes setup simple on Windows, Mac, and Linux.

## Troubleshooting

- **"Missing HIGHRISE_API_TOKEN or HIGHRISE_ROOM_ID"**: the `.env` file is missing, empty, or in the wrong folder. It must sit next to `bot.py`. Real environment variables with the same names also work.
- **Bot connects, then leaves right away**: check the room ID, check the token, and make sure the bot has **designer** rights in that room. Regenerate the token if you think it leaked.
- **`Aye DJ!` does nothing**: check that the room name matches the `"rooms"` list in `config.json`, that the `"move"` command is enabled, and that you are the room owner or staff.
- **DJ says it has no access to that room**: add that room to the `"rooms"` list in `config.json`, then restart the bot.
- **DJ could not move and stayed**: give the bot designer rights in the target room and add it to that room at <https://create.highrise.game/dashboard/my-rooms>. Check the Room ID too.
- **Nobody can move DJ for a few seconds**: staff move cooldown is on (20 seconds by default). Wait and try again.
- **"Could not read config.json"**: a comma or quote is wrong in `config.json`. Fix it and start again.
- **Nothing happens on a command**: check `config.json` for that command's `"name"` and `"enabled"`, and check the prefix.
- **Bot cannot create**: Highrise limits who can create bots. Keep your account in good standing and try again later, or ask in the Highrise Discord.

## Rules and safety

- Uses only the official Highrise Bot API. No account automation, no spam, no exploiting.
- Chat is paced to about one message per second, and commands have cooldowns, to respect the API rate limits.
- Guests cannot move the bot. Only the room owner and staff can.
- The bot owner is responsible for what the bot does. Follow the Highrise Community Guidelines.
- Never commit `.env` or share your token. If a token leaks, regenerate it in the dashboard.

Run the offline checks (no token needed): `python -m unittest discover -s tests -v`

Official docs: [Highrise Bots Overview](https://create.highrise.game/learn/bots/overview) · [Creating a Bot](https://create.highrise.game/learn/bots/guides/creating-a-bot) · [Bot API](https://create.highrise.game/learn/bots/api/overview) · [Help: What is a Highrise bot?](https://support.highrise.game/en/articles/17758777-what-is-a-highrise-bot-and-how-do-i-make-one)
