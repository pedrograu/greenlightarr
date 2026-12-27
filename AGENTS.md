# Notes for coding agents

Greenlightarr is a Telegram bot that approves Seerr requests and lets one owner pick the release Radarr or Sonarr downloads. The README covers setup and behaviour.

## Files

The program is the `greenlightarr` package. Run it with `python3 -m greenlightarr`.

- `__main__.py`: reads the settings and starts the bot.
- `bot.py`: `Bot`, with the main loop, recovery after a restart, and where each tap or text goes.
- `requests.py`: `Requests`, with new requests, approving and rejecting, and the messages that offer what to do next.
- `lookup.py`: `Lookup`, for titles found in Seerr from the chat.
- `downloads.py`: `Downloads`, which searches, sends the release picked and watches it arrive.
- `reminders.py`: `Reminders`, for titles that wait.
- `chat.py`: `Chat`, the only place that sends or edits messages.
- `dates.py`, `releases.py`: functions that read and describe what the services return. They call nothing.
- `api.py`, `store.py`, `clock.py`: HTTP calls and the log, `state.json`, and the date.

`Bot` builds the others and hands each one what it needs. They only use those before them in this order: `Chat`, `Requests`, `Downloads`, `Reminders`. `Lookup` uses `Chat` and `Requests`.

`tests/` drives the bot through `World` (`fakes.py`), a local HTTP server that imitates Telegram, Seerr, Radarr and Sonarr. `common.py` has what the tests share. Run `python3 -m unittest` (a few seconds, no network).

- `Dockerfile`, `compose.yaml`, `.env.example`: how people run it. A new setting goes in `main()` in `__main__.py`, `.env.example` and the README table.
- `.github/workflows/pr-title.yml`: checks that PR titles follow Conventional Commits.

## How it works

`Bot.run` is one loop in one thread. It long-polls Telegram for taps (up to 25 s, less when a check is due) and checks Seerr and the downloads about every 30 s. A search blocks the loop while it runs.

Each request is an entry in `Store` (`state.json`), keyed by Seerr's request ID. Its `state`:

| State | Meaning |
|---|---|
| `new` | Being added. Dropped on restart, then added again |
| `pending` | Waiting for Approve or Reject |
| `approved` | Offering a search, or a way out if Seerr couldn't pass it on. Shows stay here, with a button per season |
| `waiting` | Parked with Later. `wait` says until when, and whether it was approved before |
| `searching`, `sending` | Waiting for Radarr or Sonarr. Found on restart, they mean the bot was interrupted |
| `choosing` | A list of releases is on screen |
| `downloading` | A film was sent, and is watched until it's in the library |
| `done` | Nothing left to do |

A film's `grabbed` says that a release was sent (`unsure` if it may not be downloading), so it's watched even while the owner looks for another one.

When a title doesn't arrive, `Downloads.arrival` reads the request's status in Seerr. For a failed one, `Requests.show_failed` offers Retry, except for a show Sonarr doesn't know, and Delete.

Search results live only in memory (`Downloads.found`), because Radarr and Sonarr forget them too. A season's list holds what brings an episode not on disk; the rest is behind Other versions, except what `downloaded` finds in Sonarr's history: releases already imported whose episodes all have a file, even if from a later release. With every episode on disk, nothing is searched until the owner asks for other versions.

`describe_page` writes the lists. Each release has the number of its button and its full name, which is what tells releases apart. If Telegram's limit is near, a page holds fewer, then the names lose the title they repeat, and only then is one cut.

`Reminders.check` looks once a day, from `REMIND_HOUR`, at each title that waits. `plan` gets the dates from Seerr and, for aired episodes, the files from Sonarr (never the indexers), and decides whether to remind, ask or keep waiting. A show with reminders has `follow`, which outlives approval: `told` is the last air day already covered. A reminder is a new message, because Telegram doesn't notify about edits. Tests move the clock by replacing `clock.now`, so call it through the module.

Every message about a title starts, under it, with 🔵 the owner's turn, ⏳ on its way, ✅ ready or 🔴 a problem (❌ if it ended without a download). A problem says what happened, why, and what to do after 👉. 🔔 Later is the only way to leave a question for another day.

Two buttons stay under the chat (`KEYBOARD`): Search and Status. Text is a title to look up in Seerr only right after Search (`Bot.read`, `Bot.asking`); anything else points back to the buttons. The titles found live only in memory too (`Lookup.matches`), with their own nonce, so only the latest list's buttons work. Tapping one requests it in Seerr, in the name of the admin who owns the API key, and that list's message becomes the new request's message.

## Rules to keep

- **Nothing downloads without a tap.** Never grab a release automatically.
- **Never repeat a grab.** The Telegram offset is saved before a tap is handled, so a crash loses the tap instead of running it twice. If a grab isn't confirmed, say it may have started and don't retry.
- **Delete only failed requests.** `Requests.delete_failed` checks the status right before, and deletes the request in Seerr, never media or files.
- **Searches cost the user.** Indexers have daily limits, so search only after a tap, and check the library and the queue first.
- **Never call `/api/v3/release` without its filters** (`movieId`, or `seriesId` with `seasonNumber`). Without them it fetches the indexer's whole feed.
- **Obey only the owner.** `handle` checks the sender of every update. Each button carries a nonce, so old or made-up ones do nothing.
- **Secrets stay out of logs, messages and `state.json`.** Telegram's URL contains the token, so `ApiError` never includes a URL, and unexpected errors log only their type and place. Redirects are refused, as they would send the API key elsewhere.
- **Link only to `infoUrl`.** A release's `guid` and `downloadUrl` can carry the owner's personal key: never show or log them, nor an `infoUrl` equal to one (`page_link`).
- **Save before sending.** `show` stores a message before sending it, so a failed one goes out later.
- **Escape with `html.escape`** any text that comes from another service: messages use Telegram's HTML mode.
- **Telegram limits:** 4096 characters per message, 1024 for a photo's caption (requests with a poster) and 64 bytes per button's `callback_data`.

## Style

- Standard library only. A new file is for a new area, not for a few helpers.
- Plain English in messages, names and comments. Comments say why, not what.
- A change in behaviour comes with a test that goes through `World`, checking what the owner sees and what was sent.
- Examples use made-up data. Never add real addresses, keys, Telegram IDs or names.

## Commit messages

Use [Conventional Commits 1.0.0](https://www.conventionalcommits.org/en/v1.0.0/): `type(scope): description`, e.g. `feat(search): mark titles already in the library`.

- Types: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore`, `revert`. `feat` and `fix` are for what users notice; `style` is code formatting, not looks.
- The scope is optional: one lowercase word for the area, such as `telegram`, `seerr`, `radarr`, `sonarr`, `requests`, `search`, `releases`, `downloads`, `status`, `store`, `config` or `docker`.
- The description says in plain words what changes, starting with a lowercase imperative verb and without a full stop.
- A breaking change, such as a renamed setting, has `!` before the colon or a `BREAKING CHANGE: ...` footer.
- PRs are squash-merged, so their titles follow this too, and so does the commit of a PR that has only one. `.github/workflows/pr-title.yml` checks both.
