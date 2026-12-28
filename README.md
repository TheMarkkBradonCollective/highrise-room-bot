# Highrise Room Bot

A friendly bot for Markk's room in **Highrise**. The bot joins the room as its own avatar and helps with DJ song requests, room fun, and simple moderation.

It uses only the official Highrise Bot API (over a secure WebSocket).

## What the bot can do

- **DJ helper:** takes song requests in chat, keeps the queue, announces "now playing", shows what is next, and runs a room vote skip.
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

## What you need

- A Highrise account that can create bots. Not every account can. Highrise decides this; support cannot turn it on by hand.
- Your bot's **API token** (from the Highrise Creator Dashboard).
- Your **Room ID** (from the room's share link).
- A computer or server that **stays on**. The bot must stay running to stay in the room. If the computer sleeps or the window closes, the bot leaves the room.

## Setup (about 5 minutes)

### Step 1: Make the bot and get the token

1. On your phone or computer, open <https://create.highrise.game> and log in.
2. Open **Dashboard**, then **Bots & API Keys**.
3. Tap **Create Bot**, give your bot a name, read the notice, and confirm.
4. Open the new bot and tap **Generate API Token**.
5. Copy the token somewhere safe. **Keep it private.** Anyone with the token can control your bot.

### Step 2: Get your Room ID

1. Open Highrise and go to your room.
2. Open the room info panel (top right).
3. Tap **Share this Room**, then copy the link.
4. The Room ID is the last part of the link, after the last `/`.
   Example: `https://highrise.game/room/641b78a7ad0857b5099f55b6` → Room ID is `641b78a7ad0857b5099f55b6`.
5. Save that ID. You can also paste the whole link in the `.env` file; the bot takes the ID from it.

### Step 3: Give the bot designer rights in your room

The bot must be a designer in the room to join.

1. Go to your room and open the room info panel (top right).
2. Tap the room name at the top, then **Edit Room**.
3. Tap **Moderation & Design**.
4. Tap **Add user** and pick your bot.
5. Tap **Make Designer**.

The bot must use the same Highrise account as the room owner, or be added as a designer in another owner's room.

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

   Do **not** add quotes. Do **not** share this file. It is already in `.gitignore`, so git will not upload it.

6. Start the bot:

   ```bash
   python bot.py
   ```

7. Keep the window open. You should see "Joined room ..." and your bot avatar in the room.

**Reconnect:** if the connection drops, the bot reconnects by itself, with a short growing wait between tries. Your queue is kept while the same bot window stays open.

## Commands

The default prefix is `!`. You can change the prefix and every command name in `config.json`.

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
| `!shoutout <message>` | Staff | Sends a room shoutout (has a cooldown). |
| `!mute <@user> [minutes]` | Staff | Mutes a user. Default is 10 minutes. |
| `!kick <@user>` | Staff | Kicks a user from the room. |
| `!ban <@user>` | Staff | Bans a user from the room. |

**Who is staff?** The room owner, room designers, room moderators, and any Highrise username listed under `"designers"` in `config.json`. Names are not case-sensitive. The bot never mutes, kicks, or bans the room owner or listed designers.

The bot also says thank you with a heart reaction when someone tips the bot with Highrise gold. Tipping the bot is optional and sends gold to the bot's own wallet.

## Change commands in `config.json`

Open `config.json` in any text editor (also works on your phone with a text editor app). Then restart the bot.

- **Rename a command:** change its `"name"`. Example: `"request": { "enabled": true, "name": "sr" }` makes the command `!sr <song>`.
- **Turn a command off:** set `"enabled": false`. Example: `"ban": { "enabled": false, "name": "ban" }`.
- **Change the prefix:** change `"prefix"`, for example from `"!"` to `"?"`.
- **Add staff names:** add Highrise usernames to `"designers"`, for example `["Markk", "BestFriend"]`.
- **Change room rules:** edit `"messages"` → `"rules"`.
- **Vote skip:** `"min_votes"` is the smallest number of votes needed, `"percent"` is the share of people in the room needed, and `"window_seconds"` is how long a vote stays open.
- **Queue size:** change `"queue_limit"` (max songs in the queue).
- **Cooldowns:** `"shoutout_cooldown_seconds"` and `"tip_cooldown_seconds"`.

Keep the JSON valid: every line needs its comma, except the last one in a block.

## Files in this repo

| File | What it is |
| --- | --- |
| `bot.py` | The bot: commands, DJ queue, moderation, reconnects. |
| `config.json` | Command names, on/off switches, rules, staff names, vote skip settings. |
| `.env.example` | Template for your secret values. Copy it to `.env`. |
| `.gitignore` | Keeps `.env` out of git. |
| `requirements.txt` | Packages to install. |
| `tests/test_bot.py` | Offline checks of the command logic (no token needed). |
| `tests/test_connection.py` | Offline checks of the WebSocket connection and reconnect logic. |

Technical note: this bot uses the official Bot API WebSocket protocol directly (the same messages the official Python SDK sends). The official SDK pins an old `pendulum` package that fails to install on Python 3.10 and newer, so the bot uses `aiohttp` and `python-dotenv` only. That makes setup simple on Windows, Mac, and Linux.

## Troubleshooting

- **"Missing HIGHRISE_API_TOKEN or HIGHRISE_ROOM_ID"**: the `.env` file is missing, empty, or in the wrong folder. It must sit next to `bot.py`. Real environment variables with the same names also work.
- **Bot connects, then leaves right away**: check the room ID, check the token, and make sure the bot has **designer** rights in that room. Regenerate the token if you think it leaked.
- **"Could not read config.json"**: a comma or quote is wrong in `config.json`. Fix it and start again.
- **Nothing happens on a command**: check `config.json` for that command's `"name"` and `"enabled"`, and check the prefix.
- **Bot cannot create**: Highrise limits who can create bots. Keep your account in good standing and try again later, or ask in the Highrise Discord.

## Rules and safety

- Uses only the official Highrise Bot API. No account automation, no spam, no exploiting.
- Chat is paced to about one message per second, and commands have cooldowns, to respect the API rate limits.
- The bot owner is responsible for what the bot does. Follow the Highrise Community Guidelines.
- Never commit `.env` or share your token. If a token leaks, regenerate it in the dashboard.

Run the offline checks (no token needed): `python -m unittest discover -s tests -v`

Official docs: [Highrise Bots Overview](https://create.highrise.game/learn/bots/overview) · [Creating a Bot](https://create.highrise.game/learn/bots/guides/creating-a-bot) · [Bot API](https://create.highrise.game/learn/bots/api/overview) · [Help: What is a Highrise bot?](https://support.highrise.game/en/articles/17758777-what-is-a-highrise-bot-and-how-do-i-make-one)
