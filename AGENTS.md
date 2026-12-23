# Notes for coding agents

Greenlightarr is a Telegram bot that approves Seerr requests and lets one owner pick the release Radarr or Sonarr downloads. The README covers setup and behaviour.

## Files

- `bot.py`: the whole program.
- `fakes.py`: `World`, a local HTTP server that imitates Telegram, Seerr, Radarr and Sonarr.
- `test_bot.py`: tests that drive the bot through `World`. Run `python3 -m unittest` (a few seconds, no network).
- `Dockerfile`, `compose.yaml`, `.env.example`: how people run it. A new setting goes in `main()`, `.env.example` and the README table.
- `.github/workflows/pr-title.yml`: checks that PR titles follow Conventional Commits.

## How it works

`Bot.run` is one loop in one thread. It long-polls Telegram for taps (up to 25 s, less when a check is due) and checks Seerr and the downloads about every 30 s. A search blocks the loop while it runs.

Each request is an entry in `Store` (`state.json`), keyed by Seerr's request ID. Its `state`:

| State | Meaning |
|---|---|
| `new` | Being added. Dropped on restart, then added again |
| `pending` | Waiting for Approve or Reject |
| `approved` | Offering a search. Shows stay here, with a button per season |
| `waiting` | Parked with Remind me. `wait` says until when, and whether it was approved before |
| `searching`, `sending` | Waiting for Radarr or Sonarr. Found on restart, they mean the bot was interrupted |
| `choosing` | A list of releases is on screen |
| `downloading` | A film was sent, and is watched until it's in the library |
| `done` | Nothing left to do |

Search results live only in memory (`Bot.found`), because Radarr and Sonarr forget them too.

`Bot.check_reminders` looks once a day, from `REMIND_HOUR`, at each title that waits. `plan` gets the dates from Seerr (never the indexers) and decides whether to remind, ask or keep waiting. A show with reminders has `follow`, which outlives approval: `told` is the last air day already covered. A reminder is a new message, because Telegram doesn't notify about edits. Tests move the clock by replacing `bot.now`.

Two buttons stay under the chat (`KEYBOARD`): Search and Status. Text is a title to look up in Seerr only right after Search (`Bot.read`, `Bot.asking`); anything else points back to the buttons. The titles found live only in memory too (`Bot.matches`), with their own nonce, so only the latest list's buttons work. Tapping one requests it in Seerr, and that list's message becomes the new request's message.

## Rules to keep

- **Nothing downloads without a tap.** Never grab a release automatically.
- **Never repeat a grab.** The Telegram offset is saved before a tap is handled, so a crash loses the tap instead of running it twice. If a grab isn't confirmed, say it may have started and don't retry.
- **Searches cost the user.** Indexers have daily limits, so search only after a tap, and check the library and the queue first.
- **Never call `/api/v3/release` without its filters** (`movieId`, or `seriesId` with `seasonNumber`). Without them it fetches the indexer's whole feed.
- **Obey only the owner.** `handle` checks the sender of every update. Each button carries a nonce, so old or made-up ones do nothing.
- **Secrets stay out of logs, messages and `state.json`.** Telegram's URL contains the token, so `ApiError` never includes a URL, and unexpected errors log only their type and place. Redirects are refused, as they would send the API key elsewhere.
- **Save before sending.** `show` stores a message before sending it, so a failed one goes out later.
- **Escape with `html.escape`** any text that comes from another service: messages use Telegram's HTML mode.
- **Telegram limits:** 4096 characters per message, 1024 for a photo's caption (requests with a poster) and 64 bytes per button's `callback_data`.

## Style

- Standard library only, in one file.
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
