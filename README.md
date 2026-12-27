<div align="center">

<img src="docs/logo.svg" width="88" height="88" alt="">

# Greenlightarr

**Approve [Seerr](https://github.com/seerr-team/seerr) requests and pick the exact release to download, all in one Telegram chat.**

[Install](#install) &nbsp;·&nbsp; [Good to know](#good-to-know) &nbsp;·&nbsp; [Problems](#problems) &nbsp;·&nbsp; [Develop](#develop)

<br>

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/request-dark.webp"><img src="docs/request-light.webp" width="268" alt="A new request in the chat, with its poster, who asked and the digital release date, and the buttons Approve, Later and Reject"></picture>
<picture><source media="(prefers-color-scheme: dark)" srcset="docs/releases-dark.webp"><img src="docs/releases-light.webp" width="268" alt="After Approve, three numbered releases with quality, size, languages, tracker and full name, and a button for each one"></picture>
<picture><source media="(prefers-color-scheme: dark)" srcset="docs/search-dark.webp"><img src="docs/search-light.webp" width="268" alt="The film is now in the library. Below, a search for another title and what Seerr found"></picture>

<sub>Illustrations with the bot's own messages. The titles, releases and names are made up.</sub>

</div>

## What it does

- **You choose every download.** After you approve, the bot lists what Radarr or Sonarr finds, and nothing downloads until you tap a release. ⭐ is the one they rank best, and ⚠️ breaks one of your rules. Tap a name to open its page on the tracker.
- **See where each title stands.** 🔵 is your turn, ⏳ on its way, ✅ ready and 🔴 a problem, with what to do about it.
- **Request from the chat.** Tap 🔍 Search, type a title and tap it to request it. You see what you already have.
- **Know if it's out yet.** Each request shows when the film comes out on digital, or when the seasons air.
- **Nothing gets forgotten.** Tap 🔔 Later, and the bot writes again a week after a film's digital release, or two days after each episode airs. ℹ️ Status lists what's waiting.
- **Shows, season by season.** Each season has its own search, and lists the episodes you're missing. 🔁 shows other versions of the ones you have.
- **Small and closed.** A few short Python files with no other packages. It opens no ports and obeys only your Telegram account.

### Works nicely with Vesty

[Vesty](https://vesty.tv) is my ad-free home screen for Android TV and Google TV, for Plex libraries, coming soon to Google Play. Ask for a title from the sofa, and Greenlightarr brings you the request to approve. I haven't tested the two together yet. Vesty is optional: any request that reaches Seerr works.

## Install

You need:

- Seerr, Radarr and Sonarr, already working with your indexers and download client. All three are required.
- Docker with Compose, or Python 3.13.
- A Telegram account.

Tested with Seerr 3.5.2, Radarr 7.1.1 and Sonarr 5.0.0. Overseerr and Jellyseerr have not been tested.

### 1. Prepare Seerr

1. In **Settings → Services**, connect Radarr and Sonarr, and mark each as the default server.
2. In both, turn **off** "Enable Automatic Search". Otherwise they download a release by themselves as soon as you approve.
3. Check that the people who request don't have auto-approve permissions. The bot can only ask you about requests that wait for approval.

### 2. Create the Telegram bot and get your ID

1. In Telegram, open **@BotFather**, send `/newbot` and follow the steps. It gives you a token.
2. Open your new bot and press **Start**. A bot can't write to you before that.
3. Open [@userinfobot](https://t.me/userinfobot) and press **Start**. It replies with your numeric Telegram ID. It's a separate bot, not part of Greenlightarr.

<details>
<summary>Does Seerr already send you Telegram messages?</summary>

<br>

You can use that same bot. Then turn off "Request Pending Approval" in Seerr's Telegram notifications, or every request arrives twice. Don't share the token with any other program that *reads* messages: Telegram allows only one.

</details>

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
| `TELEGRAM_OWNER_ID` | Your numeric ID, from [@userinfobot](https://t.me/userinfobot). Make sure it's yours: that account will be able to approve and download |
| `SEERR_URL`<br>`RADARR_URL`<br>`SONARR_URL` | The address you open each one at, with its port, and its URL base if it has one |
| `SEERR_API_KEY` | Seerr: Settings → General |
| `RADARR_API_KEY`<br>`SONARR_API_KEY` | Radarr and Sonarr: Settings → General → Security |
| `TZ` | Optional. Your time zone, such as `Europe/London`, so reminders arrive from 9:00 there and not in UTC |

Inside Docker, `localhost` means the bot's own container. Use your server's address, or the service names if they all share a Docker network.

### 4. Start it

```bash
docker compose up -d --build
```

<details>
<summary>Prefer not to use another bot to get your ID?</summary>

<br>

Leave `TELEGRAM_OWNER_ID=1`, start Greenlightarr and send your own bot any message. It won't answer, but `docker compose logs` shows who wrote:

```
Ignored a message from Telegram user 123456789
```

Put your number in `TELEGRAM_OWNER_ID` and run `docker compose up -d` again.

</details>

### 5. Check that it works

1. Send the bot `/start`. It answers "I'm running", and the Search and Status buttons appear under the chat.
2. Request a title in Seerr from an account without auto-approve. The question arrives within about 30 seconds.
3. Approve it and pick a release. It should appear in your download client.

<details>
<summary><b>Run it without Docker</b></summary>

<br>

```bash
set -a; . ./.env; set +a
STATE_FILE=./state.json python3 -m greenlightarr
```

</details>

<details>
<summary><b>Update to the latest version</b></summary>

<br>

```bash
git pull
docker compose up -d --build
```

</details>

## Good to know

- **Limits.** Each search for releases and each download counts towards your indexer's limits. Looking up a title doesn't, as it only asks Seerr.
- **Old lists.** Radarr and Sonarr forget a search after about 30 minutes. After that, the bot offers a new search.
- **One owner.** One private chat, and messages in English only.

<details>
<summary><b>More about requests</b></summary>

<br>

- On the first start, the bot asks about pending requests and leaves approved ones alone.
- Titles you request from Telegram count as the Seerr admin's, so they usually need no approval. For a show, all its seasons are requested.
- If a film's download gets stuck, tap 🔍 Pick another. The first one stays in Radarr's queue until you remove it there.
- If Seerr couldn't add a title to Radarr or Sonarr, you can retry or delete the request. Deleting never removes files.
- The bot remembers its messages in `state.json`, in the `data` volume. It holds titles and who requested them, but no keys.

</details>

<details>
<summary><b>More about dates and reminders</b></summary>

<br>

- The dates come from TMDB through Seerr. The digital one is the first in any country. If it's missing, you see the cinema one.
- With no date, the bot asks you now and then whether to keep waiting. If a film is already out, you choose how long to wait.
- Reminders never search by themselves. They arrive from 9:00, in the time zone set in `TZ`.

</details>

## Problems

| What you see | What to do |
|---|---|
| `The setting … is missing or malformed` | Check that line in `.env`: no quotes inside the value, and addresses start with `http://` or `https://` |
| `Seerr: no answer` | The address is wrong, or not reachable from the container |
| `error 401` or `error 403` | The API key or the token is wrong |
| `Ignored a message from Telegram user …` when you write to the bot | `TELEGRAM_OWNER_ID` isn't your ID. Put that number in `.env` and run `docker compose up -d` again |
| `Telegram: error 409` | Another program is reading messages with the same token |
| "Seerr didn't allow it" | Use the API key from Settings → General in Seerr |
| "Not in Radarr yet", again and again | Seerr isn't connected to Radarr, or Radarr isn't its default server |
| "Downloading" right after approving, before you pick | "Enable Automatic Search" is still on in Seerr |

## Develop

```bash
python3 -m unittest
```

The tests use pretend versions of Telegram, Seerr, Radarr and Sonarr, so they need no accounts or keys. [AGENTS.md](AGENTS.md) explains how the code works and the rules it keeps.

## Legal use

Greenlightarr doesn't host, find or share any content. It only passes your choices on to Radarr and Sonarr. Use it only for content you have the right to download, such as works in the public domain or media you own or are licensed to use. You are responsible for following the laws where you live and the rules of the indexers you use.

## License

[MIT](LICENSE). Not affiliated with Seerr, Radarr, Sonarr, Plex or Telegram.
