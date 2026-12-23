# Greenlightarr

Approve [Seerr](https://github.com/seerr-team/seerr) requests and pick the exact release to download, all in one Telegram chat.

<table>
<tr>
<th>A request arrives</th>
<th>Approve, then pick a release</th>
</tr>
<tr>
<td valign="top"><img src="docs/request.png" width="360" alt="A request arrives with Approve and Reject buttons"></td>
<td valign="top"><img src="docs/releases.png" width="360" alt="After Approve, a list of releases to pick from"></td>
</tr>
<tr>
<th>Request a title from the chat</th>
<th>Shows, season by season</th>
</tr>
<tr>
<td valign="top"><img src="docs/search.png" width="360" alt="Search and Status buttons, and the titles Seerr found"></td>
<td valign="top"><img src="docs/show.png" width="360" alt="A show, with a search button per season"></td>
</tr>
</table>

<sub>Pictures made with the test fakes: the titles, releases and names are made up.</sub>

- **You choose every download.** The bot searches once in Radarr or Sonarr and lists the results. Nothing downloads until you tap one. ⭐ marks the one Radarr or Sonarr ranks best, and ⚠️ the ones outside your rules.
- **Request from the chat.** Two buttons stay under the chat: 🔍 Search and ℹ️ Status. Tap Search and type a title. The bot lists what Seerr finds, with the year and a mark for each: ✅ in the library, 🟡 partly there, ⏳ requested, ➕ can be requested. Tap one to request it.
- **Know if it's out yet.** Each request shows the film's first digital release date in any country, or when the requested seasons air. 🔜 marks a film that isn't on digital yet. The dates come from TMDB through Seerr, and some are missing.
- **Nothing gets forgotten.** Tap 🔔 Remind me on a title that isn't out yet, and the bot writes again when it's worth a look: a week after a film's digital release, or two days after each episode airs. With no date, it checks every day and asks you now and then whether to keep waiting. If it's already out but you found no good release, pick 3 days, a week or a month. Reminders never search by themselves, and ℹ️ Status lists what's waiting.
- **Films and shows.** Each season has its own search. Whole seasons come first, and you can pick several episodes from one list.
- **Quiet.** The same message is updated along the way, and changes to ✅ once the title is in your library.
- **Small and closed.** A few short Python files with no other packages. It opens no ports and obeys only your Telegram account.

## What you need

- Seerr, Radarr and Sonarr, already working with your indexers and download client. All three are required.
- Docker with Compose, or Python 3.13.
- A Telegram account.

Tested with Seerr 3.5.2, Radarr 7.1.1 and Sonarr 5.0.0. Overseerr and Jellyseerr have not been tested.

## Set it up

### 1. Prepare Seerr

1. In **Settings → Services**, connect Radarr and Sonarr, and mark each as the default server.
2. In both, turn **off** "Enable Automatic Search". Otherwise they download a release by themselves as soon as you approve.
3. Check that the people who request don't have auto-approve permissions. The bot can only ask you about requests that wait for approval.

### 2. Create the Telegram bot

1. In Telegram, open **@BotFather**, send `/newbot` and follow the steps. It gives you a token.
2. Open your new bot and press **Start**. A bot can't write to you before that.

If Seerr already sends you Telegram messages, you can use that same bot. Then turn off "Request Pending Approval" in Seerr's Telegram notifications, or every request arrives twice. Don't share the token with any other program that *reads* messages: Telegram allows only one.

### 3. Fill in the settings

```bash
git clone https://github.com/pedrograu/greenlightarr.git
cd greenlightarr
cp .env.example .env
chmod 600 .env
```

Edit `.env`:

| Setting | Where to find it |
|---|---|
| `TELEGRAM_BOT_TOKEN` | The message from @BotFather |
| `TELEGRAM_OWNER_ID` | Leave `1` for now; see step 4 |
| `SEERR_URL`, `RADARR_URL`, `SONARR_URL` | The address you open each one at, with its port, and its URL base if it has one |
| `SEERR_API_KEY` | Seerr: Settings → General |
| `RADARR_API_KEY`, `SONARR_API_KEY` | Radarr and Sonarr: Settings → General → Security |

Inside Docker, `localhost` means the bot's own container. Use your server's address, or the service names if they all share a Docker network.

### 4. Start it and find your Telegram ID

```bash
docker compose up -d --build
docker compose logs -f
```

Send your bot any message. The log shows who wrote it:

```
Ignored a message from Telegram user 123456789
```

Put that number in `TELEGRAM_OWNER_ID` and run `docker compose up -d` again. Make sure it's yours: that account will be able to approve and download.

### 5. Check that it works

1. Send the bot `/start`. It answers "I'm running", and the Search and Status buttons appear under the chat.
2. Request a title in Seerr from an account without auto-approve. The question arrives within about 30 seconds.
3. Approve it and pick a release. It should appear in your download client.

## Good to know

- Requests approved before the first start are left alone. Requests still pending are announced.
- Requests that Seerr approves at once, such as an admin's own, only get a "Find releases" button.
- A title requested from Telegram is requested in the name of Seerr's admin account, which owns the API key, so Seerr usually approves it at once. For a show, every season that isn't requested yet is requested.
- Looking up a title searches Seerr, not your indexers, so it doesn't count towards their limits.
- Radarr and Sonarr forget a search after about 30 minutes. A tap on an older list downloads nothing and offers a new search.
- Each search and download counts towards your indexer's limits.
- A request you haven't approved stays pending in Seerr while it waits for a reminder.
- Reminders arrive from 9:00 in the container's time zone, which is UTC unless you set `TZ` in `.env`, such as `TZ=Europe/London`.
- The bot remembers its messages in `state.json`, in the `data` volume. It holds titles and who requested them, but no keys.
- One owner, one private chat, and messages in English only.

## Problems

| What you see | What to do |
|---|---|
| `The setting … is missing or malformed` | Check that line in `.env`: no quotes inside the value, and addresses start with `http://` or `https://` |
| `Seerr: no answer` | The address is wrong, or not reachable from the container |
| `error 401` or `error 403` | The API key or the token is wrong |
| `Telegram: error 409` | Another program is reading messages with the same token |
| "It hasn't reached Radarr" | Seerr isn't connected to Radarr, or Radarr isn't its default server |
| "Already downloading" right after approving | "Enable Automatic Search" is still on in Seerr |

## Without Docker

```bash
set -a; . ./.env; set +a
STATE_FILE=./state.json python3 -m greenlightarr
```

## Update

```bash
git pull
docker compose up -d --build
```

## Develop

```bash
python3 -m unittest
```

The tests use pretend versions of Telegram, Seerr, Radarr and Sonarr, so they need no accounts or keys. [AGENTS.md](AGENTS.md) explains how the code works and the rules it keeps.

## Legal use

Greenlightarr doesn't host, find or share any content. It only passes your choices on to Radarr and Sonarr. Use it only for content you have the right to download, such as works in the public domain or media you own or are licensed to use. You are responsible for following the laws where you live and the rules of the indexers you use.

## License

[MIT](LICENSE). Not affiliated with Seerr, Radarr, Sonarr or Telegram.
