"""Telegram bot: approve Seerr requests and pick the releases to download."""

import html
import json
import math
import os
import re
import secrets
import signal
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

SEERR_INTERVAL = 30
LONG_POLL = 25
ARRIVAL_WAIT = 60
OUTAGE_ALERT_AFTER = 600
PAGE_SIZE = 5
MATCHES = 8
LIST_LIFE = 1800  # Radarr and Sonarr forget a search after about this long

# Reminders, in days.
AFTER_DIGITAL = 7  # the date is the first in any country, and good releases take a few days
AFTER_EPISODE = 2
AFTER_CINEMAS = 60  # when to ask about a film that still has no digital date
ASK_AGAIN = 30
REMIND_HOUR = 9  # no reminders at night
LATER = [("3 days", 3), ("1 week", 7), ("1 month", 30)]
POSTERS = "https://image.tmdb.org/t/p/w780"
CAPTION_LIMIT = 1024  # Telegram's, for the text under a picture

# Radarr and Sonarr can live under a path, such as http://server/radarr.
ADDRESS = r"https?://[\w.:-]+(/[\w./-]*)?"

# TMDB's types of film release, which Seerr passes on.
LIMITED_CINEMAS, CINEMAS, DIGITAL = 2, 3, 4

PENDING, APPROVED, DECLINED, FAILED, COMPLETED = 1, 2, 3, 4, 5

# Buttons kept under the chat, in place of the phone's keyboard. Each sends its own label.
SEARCH_BUTTON, STATUS_BUTTON = "🔍 Search", "ℹ️ Status"
KEYBOARD = {
    "keyboard": [[{"text": SEARCH_BUTTON}, {"text": STATUS_BUTTON}]],
    "is_persistent": True,
    "resize_keyboard": True,
}
# Not force_reply: it would take the buttons' place, and the list of titles can't bring them back.
ASK_TITLE = {**KEYBOARD, "input_field_placeholder": "Title of a film or show"}

# What Seerr knows of a title, from its mediaInfo.status. Unknown ones can be requested.
IN_LIBRARY = {2: ("⏳", "Requested"), 3: ("⏳", "Requested"), 4: ("🟡", "Partly in the library"),
              5: ("✅", "In the library"), 6: ("⛔", "Blocklisted")}


def now():
    return datetime.now()


def today():
    return now().date()


def in_days(number):
    return today() + timedelta(days=number)


def log(message):
    print(message, file=sys.stderr, flush=True)


class ApiError(Exception):
    """Its text is safe to log and show: it never holds a URL, which for Telegram has the token."""

    def __init__(self, service, status=None, detail=""):
        self.service, self.status, self.detail = service, status, detail
        super().__init__(f"{service}: {f'error {status}' if status else 'no answer'}")


class NoRedirects(urllib.request.HTTPRedirectHandler):
    """Following a redirect would send the API key to another address."""

    def redirect_request(self, *args):
        return None


class Api:
    opener = urllib.request.build_opener(NoRedirects, urllib.request.ProxyHandler({}))

    def __init__(self, service, base, headers=None):
        self.service, self.base, self.headers = service, base.rstrip("/"), headers or {}

    def call(self, method, path, query=None, body=None, timeout=20):
        # Every special character escaped, as Seerr's own pages send a search.
        encoded = urllib.parse.urlencode(query, quote_via=urllib.parse.quote) if query else ""
        url = self.base + path + ("?" + encoded if encoded else "")
        data = None if body is None else json.dumps(body).encode()
        try:
            request = urllib.request.Request(
                url, data, {**self.headers, "Content-Type": "application/json"}, method=method
            )
            with self.opener.open(request, timeout=timeout) as response:
                return json.loads(response.read() or b"null")
        except urllib.error.HTTPError as error:
            with error:
                detail = error.read(2000).decode(errors="replace")
            raise ApiError(self.service, error.code, detail) from None
        except Exception:
            raise ApiError(self.service) from None


class Store:
    def __init__(self, path):
        self.path = path
        try:
            with open(path) as file:
                self.data = json.load(file)
        except FileNotFoundError:
            self.data = {"offset": 0, "baseline": False, "requests": {}}

    def save(self):
        temporary = self.path + ".new"
        with open(temporary, "w") as file:
            json.dump(self.data, file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, self.path)


def short(text, length):
    return text if len(text) <= length else text[: length - 1] + "…"


def gigabytes(size):
    return f"{size / 1e9:.1f} GB"


def quality_name(release):
    return ((release.get("quality") or {}).get("quality") or {}).get("name") or "Unknown quality"


def match_name(result):
    name = result.get("title") or result.get("name") or "Untitled"
    year = (result.get("releaseDate") or result.get("firstAirDate") or "")[:4]
    return f"{name} ({year})" if year else name


def requestable(result):
    """A show can still be requested while some of its seasons are missing."""
    status = (result.get("mediaInfo") or {}).get("status")
    if result["mediaType"] == "tv":
        return status not in (5, 6)
    return status not in (2, 3, 4, 5, 6)


def fits_caption(text):
    """Telegram counts the text without its HTML, and most emoji as two."""
    plain = html.unescape(re.sub(r"<[^>]+>", "", text))
    return len(plain.encode("utf-16-le")) // 2 <= CAPTION_LIMIT


def season_name(season):
    return f"Season {season}" if season else "Specials"


def read_date(text):
    """TMDB gives a day, with or without a time. None if it's missing or malformed."""
    try:
        return date.fromisoformat((text or "")[:10])
    except ValueError:
        return None


def since(day):
    """Says whether the day has come: "since 14 May 2024" or "from 20 January 2030"."""
    return f"{'since' if day <= today() else 'from'} {day.day} {day:%B %Y}"


def day_name(day):
    return f"{day.day} {day:%B}" + (f" {day.year}" if day.year != today().year else "")


def film_days(details):
    """The first digital and cinema days in any country, or None for each one not known."""
    found = [
        (release.get("type"), read_date(release.get("release_date")))
        for country in (details.get("releases") or {}).get("results") or []
        for release in country.get("release_dates") or []
    ]
    digital = [day for kind, day in found if day and kind == DIGITAL]
    cinemas = [day for kind, day in found if day and kind in (LIMITED_CINEMAS, CINEMAS)]
    return min(digital, default=None), min(cinemas, default=None)


def film_dates(details):
    """Good releases tend to appear with the digital one."""
    digital, cinemas = film_days(details)
    if digital and digital > today():
        return f"🔜 <b>Not out yet: on digital {since(digital)}</b>"
    if digital:
        return f"📅 On digital {since(digital)}"
    text = "📅 No digital date known"
    return f"{text} · in cinemas {since(cinemas)}" if cinemas else text


def show_dates(details, seasons):
    """TMDB has no digital dates for shows. With many seasons, the first and last are enough."""
    days = {s.get("seasonNumber"): read_date(s.get("airDate")) for s in details.get("seasons") or []}
    seasons = [s for s in seasons if s] or seasons  # specials only matter on their own
    return "\n".join(
        f"📅 {season_name(s)}: " + (f"on air {since(days[s])}" if days.get(s) else "no air date known")
        for s in sorted({*seasons[:1], *seasons[-1:]})
    )


def has_ended(details):
    return details.get("status") in ("Ended", "Canceled")


def episode_names(episodes):
    """Such as "Season 2 E03, E04", from (day, season, number) of each episode."""
    seasons = {}
    for _, season, number in sorted(episodes, key=lambda e: e[1:]):
        seasons.setdefault(season, []).append(f"E{number:02}")
    return "; ".join(
        f"{season_name(s)} " + (", ".join(e) if len(e) <= 5 else f"{e[0]} to {e[-1]}")
        for s, e in seasons.items()
    )


def covers(release):
    """What part of a show a release holds. Empty for a film."""
    seasons = release.get("seasonNumbers") or []
    if len(seasons) > 1:
        return f"Seasons {min(seasons)}-{max(seasons)}"
    if release.get("fullSeason"):
        return "Full season"
    episodes = release.get("mappedEpisodeNumbers") or release.get("episodeNumbers") or []
    return "+".join(f"E{number:02}" for number in episodes)


def describe(number, release, length=150):
    languages = ", ".join(l["name"] for l in release.get("languages") or []) or "Unknown language"
    languages = short(languages, 40)
    facts = [quality_name(release), languages, gigabytes(release.get("size") or 0)]
    if covers(release):
        facts.insert(0, covers(release))
    if release.get("seeders") is not None:
        facts.append(f"{release['seeders']} seeders")
    lines = [f"{star(number, release)}<b>{number}.</b> {html.escape(' · '.join(facts))}"]
    lines.append(f"<i>{html.escape(short(release.get('title') or '', length))}</i>")
    if release.get("sent"):
        lines.append("⬇️ Downloading")
    elif release.get("rejected"):
        reason = (release.get("rejections") or ["outside your rules"])[0]
        lines.append(f"⚠️ {html.escape(short(reason, min(length, 120)))}")
    return "\n".join(lines)


def describe_page(title, page):
    """Long names are cut only as much as it takes to fit under the poster."""
    for length in (150, 120, 90, 60, 40, 20):
        text = "\n\n".join([title, *(describe(i + 1, r, length) for i, r in page)])
        if fits_caption(text):
            break
    return text


def star(number, release):
    """Radarr and Sonarr rank their best release first, and the lists keep that order."""
    return "⭐ " if number == 1 and not release.get("rejected") else ""


def button_label(number, release):
    facts = [str(number), covers(release), quality_name(release), gigabytes(release.get("size") or 0)]
    mark = "⚠️ " if release.get("rejected") else star(number, release)
    return mark + " · ".join(filter(None, facts))


def usable_for_film(releases, movie_id):
    """Only releases Radarr matched to this film, the ones inside its rules first, in its order."""
    matched = [
        r for r in releases
        if r.get("downloadAllowed") and r.get("mappedMovieId") in (None, movie_id)
    ]
    return sorted(matched, key=lambda r: bool(r.get("rejected")))


def usable_for_season(releases, series_id, season):
    """Like films, with whole seasons before single episodes."""
    matched = [
        r for r in releases
        if r.get("downloadAllowed")
        and r.get("mappedSeriesId") in (None, series_id)
        and (r.get("mappedSeasonNumber") in (None, season) or season in (r.get("seasonNumbers") or []))
    ]
    return sorted(
        matched,
        key=lambda r: (
            bool(r.get("rejected")),
            not r.get("fullSeason"),
            r.get("mappedEpisodeNumbers") or r.get("episodeNumbers") or [],
        ),
    )


class Bot:
    def __init__(self, telegram, seerr, radarr, sonarr, owner, store, sleep=time.sleep):
        self.telegram, self.seerr = telegram, seerr
        self.radarr, self.sonarr = radarr, sonarr
        self.owner, self.store, self.sleep = owner, store, sleep
        self.requests = store.data["requests"]
        self.found = {}  # request id -> (season or None, releases); Radarr and Sonarr forget them too
        self.matches = None  # the latest titles found in Seerr, with their nonce and message
        self.asking = False  # Search was tapped, so the next text is a title
        self.listed = {}  # request id -> when its releases were found
        self.retry = {}  # request id -> when to check its dates again after an error
        self.seerr_down_since = None
        self.outage_told = False

    # Messages

    def show(self, key, state, text, buttons=()):
        """Saved before it is sent, so a message that fails to go out is sent later."""
        entry = self.requests[key]
        nonce = secrets.token_hex(4)
        if state != "waiting":
            entry.pop("wait", None)  # any other step ends the wait
        if state == "done":
            entry.pop("follow", None)
        entry.update(
            state=state,
            nonce=nonce,
            undelivered=True,
            text=f"<b>{html.escape(entry['title'])}</b>\n{text}",
            buttons=[
                [{"text": label, "callback_data": ":".join([action, key, nonce, *map(str, extra)])}]
                for label, action, *extra in buttons
            ],
        )
        self.store.save()
        self.deliver(key)

    def deliver(self, key):
        entry = self.requests[key]
        try:
            try:
                self.send_entry(entry)
            except ApiError as error:
                if error.status != 400 or not entry.get("poster"):
                    raise
                # The buttons matter more than a poster Telegram can't use.
                log(f"Request {key}: sent without its poster ({error})")
                entry["poster"] = None
                self.send_entry(entry)
        except ApiError as error:
            log(f"Request {key}: message not sent, will retry ({error})")
            return
        entry["undelivered"] = False
        self.store.save()

    def send_entry(self, entry):
        """A photo with the text as its caption, or only text for a title without a poster."""
        common = {
            "chat_id": self.owner, "reply_markup": {"inline_keyboard": entry["buttons"]},
        }
        text = {"text": entry["text"], "parse_mode": "HTML",
                "link_preview_options": {"is_disabled": True}}
        caption = {"caption": entry["text"], "parse_mode": "HTML"}
        # Telegram downloads the poster itself.
        poster = POSTERS + entry["poster"] if entry.get("poster") else None
        if entry.get("message_id"):
            if entry.get("photo"):
                edited = self.edit(entry["message_id"], {**common, **caption}, "Caption")
            elif poster:
                # Turns a text message, such as the list of titles found, into a photo.
                media = {"type": "photo", "media": poster, **caption}
                edited = self.edit(entry["message_id"], {**common, "media": media}, "Media")
                entry["photo"] = edited
            else:
                edited = self.edit(entry["message_id"], {**common, **text})
            if edited:
                return
        if poster:
            sent = self.telegram.call(
                "POST", "/sendPhoto", body={**common, "photo": poster, **caption}
            )
        else:
            sent = self.telegram.call("POST", "/sendMessage", body={**common, **text})
        entry.update(message_id=sent["result"]["message_id"], photo=bool(poster))

    def edit(self, message_id, message, part="Text"):
        """False if the message is gone, for example because the owner deleted it."""
        try:
            self.telegram.call("POST", f"/editMessage{part}", body={**message, "message_id": message_id})
        except ApiError as error:
            if error.status != 400:
                raise
            return "message is not modified" in error.detail
        return True

    def say(self, text, markup=KEYBOARD):
        """Plain text, which also brings the buttons back under the chat."""
        body = {"chat_id": self.owner, "text": text, "reply_markup": markup}
        self.telegram.call("POST", "/sendMessage", body=body)

    # Seerr

    def sync(self):
        """Tell the owner about new requests, and about ones decided in Seerr itself."""
        pending = self.list_requests("pending")
        approved = self.list_requests("processing")

        if not self.store.data["baseline"]:
            for request in approved:
                # setdefault: a title requested from Telegram may already be here.
                self.requests.setdefault(str(request["id"]), {"title": "", "state": "done"})
            self.store.data["baseline"] = True
            self.store.save()

        for request in reversed(pending):
            if str(request["id"]) not in self.requests:
                self.ask(self.add(request), request)
        for request in reversed(approved):
            if str(request["id"]) not in self.requests:
                key = self.add(request)
                self.offer_search(key, self.with_dates(key, "✅ Requested and already approved."))

        waiting = {str(r["id"]) for r in pending}
        for key, entry in list(self.requests.items()):
            if key not in waiting and not self.approved(entry):
                self.decided_elsewhere(key)

    def list_requests(self, status):
        query = {"filter": status, "take": 100, "sort": "added"}
        return self.seerr.call("GET", "/api/v1/request", query)["results"]

    def add(self, request):
        key, kind, tmdb = str(request["id"]), request["type"], request["media"]["tmdbId"]
        seasons = sorted(s["seasonNumber"] for s in request.get("seasons") or [])
        poster, dates, ended = None, "", False
        try:
            details = self.seerr.call("GET", f"/api/v1/{kind}/{int(tmdb)}")
            poster = details.get("posterPath")
            name = details.get("title") or details.get("name") or ""
            year = (details.get("releaseDate") or details.get("firstAirDate") or "")[:4]
            title = f"{name} ({year})" if year else name
            ended = has_ended(details)
            dates = film_dates(details) if kind == "movie" else show_dates(details, seasons)
        except ApiError:
            title = ""
        title = title or f"{'Film' if kind == 'movie' else 'Show'} with TMDB number {tmdb}"
        self.requests[key] = {
            "title": title, "type": kind, "tmdb": tmdb, "poster": poster, "dates": dates,
            "state": "new",
        }
        if kind == "tv":
            self.requests[key].update(
                tvdb=request["media"].get("tvdbId"), seasons=seasons, ended=ended
            )
        return key

    def with_dates(self, key, text):
        return "\n".join(filter(None, [text, self.requests[key]["dates"]]))

    def ask(self, key, request):
        who = html.escape((request.get("requestedBy") or {}).get("displayName") or "Someone")
        text = f"⏳ Requested by {who}."
        if request["type"] == "tv":
            names = ", ".join(map(season_name, self.requests[key]["seasons"]))
            text = f"⏳ Show requested by {who}: {names or 'no season given'}."
        self.requests[key].update(question=self.with_dates(key, text), who=who)
        self.show_question(key)

    def show_question(self, key, problem=""):
        entry = self.requests[key]
        text = entry["question"] + (f"\n\n{problem}" if problem else "")
        self.show(key, "pending", text, [
            ("✅ Approve", "approve"),
            (entry.get("later") or "🔔 Remind me", "remind"),
            ("❌ Reject", "reject"),
        ])

    def offer_search(self, key, text, label="🔍 Find releases"):
        if self.requests[key]["type"] == "tv":
            self.offer_seasons(key, text)
            return
        self.show(key, "approved", text, [
            (label, "search"), ("🔔 Remind me later", "remind"), ("Not now", "leave"),
        ])

    def offer_seasons(self, key, text):
        """Stays in the chat, as a season still airing is searched again for new episodes."""
        entry = self.requests[key]
        sent = []
        for season, parts in entry.get("sent", {}).items():
            filed = entry.get("filed", {}).get(season, [])
            for mark, some in (("✅", filed), ("⬇️", [p for p in parts if p not in filed])):
                if some:
                    names = ", ".join(dict.fromkeys(some))
                    sent.append(f"{mark} {season_name(int(season))}: {names}")
        text = "\n".join(filter(None, [text, *sent])) or "✅ Approved. Pick a season to search."
        buttons = [(f"🔍 {season_name(s)}", "search", s) for s in entry["seasons"]]
        if entry.get("follow"):
            buttons.append(("🔕 Stop reminders", "unfollow"))
        elif not entry.get("ended"):
            buttons.append(("🔔 Remind me of new episodes", "remind"))
        self.show(key, "approved", text, buttons)

    def decided_elsewhere(self, key):
        try:
            status = self.seerr.call("GET", f"/api/v1/request/{key}")["status"]
        except ApiError as error:
            if error.status != 404:
                raise
            self.show(key, "done", "❌ Deleted in Seerr.")
            return
        if status == DECLINED:
            self.show(key, "done", "❌ Rejected in Seerr.")
        elif status == COMPLETED:
            self.show(key, "done", "✅ Already in the library.")
        elif status == FAILED:
            self.show(key, "done", "⚠️ Approved, but Seerr couldn't pass it on. Open Seerr to retry.")
        elif status == APPROVED:
            self.offer_search(key, "✅ Approved in Seerr.")

    # Titles sent to the bot

    def read(self, text):
        """Text is a title only right after Search, so nothing is looked up by accident."""
        text = text.strip()
        asking, self.asking = self.asking, False
        if text == SEARCH_BUTTON:
            self.asking = True
            self.say("Which title? Send the name of a film or show.", ASK_TITLE)
        elif text == STATUS_BUTTON or text.startswith("/"):
            waiting = sum(e["state"] == "pending" for e in self.requests.values())
            text = f"I'm running. Requests waiting for you: {waiting}."
            self.say("\n".join([text, *self.waiting_list()]))
        elif asking and text:
            self.look_up(text[:100])
        else:
            self.say(f"Tap {SEARCH_BUTTON} to look up a title.")

    def look_up(self, query):
        """Seerr searches TMDB, not the indexers, so this costs nothing."""
        try:
            found = self.seerr.call("GET", "/api/v1/search", {"query": query, "page": 1})
        except ApiError as error:
            self.say(f"⚠️ The search in Seerr didn't work ({error}).")
            return
        results = [
            r for r in (found or {}).get("results") or [] if r.get("mediaType") in ("movie", "tv")
        ][:MATCHES]
        if not results:
            self.say(f"Nothing in Seerr matches “{query}”.")
            return
        nonce = secrets.token_hex(4)
        lines, buttons = [f"Found in Seerr for “{html.escape(query)}”:"], []
        for index, result in enumerate(results):
            kind = "🎬" if result["mediaType"] == "movie" else "📺"
            name = match_name(result)
            mark, note = IN_LIBRARY.get((result.get("mediaInfo") or {}).get("status"), ("➕", ""))
            lines.append(
                f"{mark} {kind} <b>{html.escape(name)}</b>" + (f" · {note}" if note else "")
            )
            if requestable(result):
                data = f"pick:matches:{nonce}:{index}"
                buttons.append([{"text": f"➕ {short(name, 40)}", "callback_data": data}])
        if not buttons:
            lines.append("\nNothing here can be requested.")
        sent = self.telegram.call("POST", "/sendMessage", body={
            "chat_id": self.owner,
            "text": "\n".join(lines),
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
            "reply_markup": {"inline_keyboard": buttons},
        })
        self.matches = {
            "nonce": nonce,
            "message_id": sent["result"]["message_id"],
            "results": [
                {"type": r["mediaType"], "tmdb": r["id"], "name": match_name(r)} for r in results
            ],
        }

    def pick(self, index):
        """Request the title in Seerr. The list then becomes that request's message."""
        match, message_id = self.matches["results"][index], self.matches["message_id"]
        self.matches = None  # so a second tap on the list does nothing
        body = {"mediaType": match["type"], "mediaId": int(match["tmdb"])}
        if match["type"] == "tv":
            body["seasons"] = "all"
        try:
            request = self.seerr.call("POST", "/api/v1/request", body=body)
        except ApiError as error:
            if error.status == 409:
                problem = "⏳ It's already requested in Seerr."
            elif error.status == 403:
                problem = "⚠️ Seerr refused it: a request limit, or a missing permission."
            elif error.status is None:
                problem = "⚠️ Seerr didn't answer. If the request went through, it shows up here soon."
            else:
                problem = f"⚠️ The request didn't work ({error}). Send the title again to retry."
            self.tell_match(message_id, match, problem)
            return
        if not isinstance(request, dict) or "id" not in request:
            # Seerr answers like this when every season is already requested.
            self.tell_match(message_id, match, "Nothing left to request in Seerr.")
            return
        request.setdefault("type", match["type"])
        request["media"] = {"tmdbId": match["tmdb"], **(request.get("media") or {})}
        key = self.add(request)
        self.requests[key]["message_id"] = message_id
        log(f"Request {key}: made from Telegram")
        if request.get("status") == PENDING:
            self.ask(key, request)
        else:
            self.offer_search(key, self.with_dates(key, "✅ Requested."))

    def tell_match(self, message_id, match, text):
        message = {
            "chat_id": self.owner,
            "text": f"<b>{html.escape(match['name'])}</b>\n{text}",
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
            "reply_markup": {"inline_keyboard": []},
        }
        if not self.edit(message_id, message):
            self.telegram.call("POST", "/sendMessage", body=message)

    # Buttons

    def approve(self, key):
        if not self.decide(key, "approve"):
            return
        seasons = self.requests[key].get("seasons")
        if seasons is None:
            self.search(key)
        elif len(seasons) == 1:
            self.search(key, seasons[0])
        else:
            self.offer_search(key, "")

    def reject(self, key):
        if self.decide(key, "decline"):
            self.show(key, "done", "❌ Rejected.")

    def decide(self, key, decision):
        try:
            self.seerr.call("POST", f"/api/v1/request/{key}/{decision}")
            log(f"Request {key}: {decision}")
            return True
        except ApiError as error:
            if error.status in (404, 409):
                self.decided_elsewhere(key)
            else:
                self.go_back(key, f"⚠️ That didn't work ({error}). Try again.")
            return False

    # Reminders

    def approved(self, entry):
        """Whether Seerr's question is settled. A request can wait before or after that."""
        if entry["state"] == "waiting":
            return entry["wait"]["approved"]
        return entry["state"] != "pending"

    def remind(self, key, delay=AFTER_DIGITAL):
        """Wait for the title's dates, or let the owner say when if they are of no more help."""
        self.found.pop(key, None)
        entry = self.requests[key]
        wait = {"approved": self.approved(entry), "delay": delay}
        # What aired before this is out already.
        follow = {"told": in_days(-AFTER_EPISODE).isoformat()} if entry["type"] == "tv" else None
        try:
            step, text = self.plan(key, wait, follow)
        except ApiError as error:
            self.go_back(key, f"⚠️ I couldn't check the dates ({error}). Try again.")
            return
        if step != "wait":
            self.offer_times(key)
            return
        if follow:
            entry["follow"] = follow
            if wait["approved"]:
                self.offer_seasons(key, f"🔔 {text}")
                return
        entry["wait"] = wait
        self.show_wait(key)

    def plan(self, key, wait, follow):
        """What to do today, and the text for it: "wait", "remind", "ask" or "over".

        Only asks Seerr, which gets the dates from TMDB, so it never costs a search."""
        entry = self.requests[key]
        details = self.seerr.call("GET", f"/api/v1/{entry['type']}/{int(entry['tmdb'])}")
        if follow:
            step, text, note = self.plan_show(entry, details, wait, follow)
            follow["note"] = note
        else:
            step, text, note = self.plan_film(details, wait)
        wait.update(text=text, note=note)
        return step, text

    def plan_film(self, details, wait):
        digital, cinemas = film_days(details)
        wait["digital"] = digital.isoformat() if digital else None
        if digital:
            due = digital + timedelta(days=wait["delay"])
            if due <= today():
                return "remind", f"Out on digital {since(digital)}.", ""
            text = f"On digital {since(digital)}. I'll remind you on {day_name(due)}."
            return "wait", text, day_name(due)
        return self.plan_question(wait, "digital date", cinemas)

    def plan_show(self, entry, details, wait, follow):
        episodes, unknown = self.episodes(entry, details)
        told, out = read_date(follow["told"]), in_days(-AFTER_EPISODE)
        aired = [e for e in episodes if told < e[0] <= out]
        coming = [e for e in episodes if e[0] > out]
        latest = max((e[0] for e in episodes), default=None)
        # TMDB may list the next episode late, so a season isn't over as soon as its list is.
        fresh = "note" in follow and latest and latest > in_days(-ASK_AGAIN)
        follow["over"] = not coming and (has_ended(details) or not (unknown or fresh))
        if aired:
            follow["told"] = out.isoformat()
            return "remind", f"Aired: {episode_names(aired)}.", "no date yet"
        if coming:
            first = min(coming)[0]
            names = episode_names([e for e in coming if e[0] == first])
            due = day_name(first + timedelta(days=AFTER_EPISODE))
            text = (f"I'll remind you {AFTER_EPISODE} days after each episode airs. "
                    f"Next: {names}, on {due}.")
            return "wait", text, f"{names}, {due}"
        if follow["over"]:
            return "over", "Every episode has aired.", ""
        if wait["approved"]:
            return "wait", "No dates yet for new episodes. I check every day.", "no date yet"
        return self.plan_question(wait, "date for new episodes")

    def plan_question(self, wait, missing, cinemas=None):
        """Without a date, ask from time to time, as TMDB may never get one."""
        days = [read_date(wait.get("ask")), cinemas and cinemas + timedelta(days=AFTER_CINEMAS)]
        ask = max(filter(None, days), default=None)
        if not wait.get("ask") and (not ask or ask <= today()):
            ask = in_days(ASK_AGAIN)
        wait["ask"] = ask.isoformat()
        if ask <= today():
            return "ask", f"Still no {missing}. Keep waiting?", ""
        text = (f"No {missing} yet. I check every day, and I'll ask you on {day_name(ask)} "
                "if there's still none.")
        return "wait", text, f"no date yet, I'll ask on {day_name(ask)}"

    def episodes(self, entry, details):
        """(day, season, number) of each episode that matters, and whether some have no date."""
        listed = {s.get("seasonNumber") for s in details.get("seasons") or []}
        current = (details.get("lastEpisodeToAir") or {}).get("seasonNumber") or 0
        found, unknown = [], False
        for season in [s for s in entry["seasons"] if s] or entry["seasons"]:
            if season and season < current:
                continue  # it aired whole, so there's no need to ask Seerr for it
            if season not in listed:
                unknown = True
                continue
            path = f"/api/v1/tv/{int(entry['tmdb'])}/season/{int(season)}"
            episodes = self.seerr.call("GET", path).get("episodes") or []
            days = [(read_date(e.get("airDate")), season, e["episodeNumber"]) for e in episodes]
            found += [e for e in days if e[0]]
            unknown = unknown or not days or any(not e[0] for e in days)
        return found, unknown

    def show_wait(self, key, problem=""):
        entry = self.requests[key]
        wait = entry["wait"]
        text = f"🔔 {wait['text']}" + (f"\n\n{problem}" if problem else "")
        if not wait["approved"]:
            others = [("✅ Approve now", "approve"), ("❌ Reject", "reject")]
        elif entry["type"] == "tv":
            others = [("Back to the seasons", "leave")]
        else:
            others = [("🔍 Search now", "search"), ("🔕 Stop waiting", "leave")]
        self.show(key, "waiting", text, [("📅 Change", "times"), *others])

    def offer_times(self, key):
        entry = self.requests[key]
        digital = read_date((entry.get("wait") or {}).get("digital"))
        delays = [("On release day", 0), ("3 days after", 3), ("1 week after", 7)]
        buttons = [
            (label, "delay", days) for label, days in delays
            if digital and digital + timedelta(days=days) > today()
        ]
        text = f"On digital {since(digital)}. When do I remind you?" if buttons else (
            "When do I remind you?" if entry["state"] == "waiting"
            else "It's already out, so no date to wait for. When do I remind you?"
        )
        buttons = buttons or [(label, "snooze", days) for label, days in LATER]
        state = entry["state"] if entry["state"] in ("pending", "waiting") else "approved"
        self.show(key, state, f"🔔 {text}", [*buttons, ("Back", "back")])

    def snooze(self, key, days):
        entry = self.requests[key]
        day = in_days(days)
        entry["wait"] = {
            "approved": self.approved(entry), "snooze": day.isoformat(),
            "text": f"I'll remind you on {day_name(day)}.", "note": day_name(day),
        }
        entry.pop("follow", None)  # the owner's own date replaces the episodes'
        self.show_wait(key)

    def go_back(self, key, problem=""):
        entry = self.requests[key]
        if entry.get("wait"):
            self.show_wait(key, problem)
        elif not self.approved(entry):
            self.show_question(key, problem)
        elif problem:
            self.offer_search(key, problem)
        else:
            self.leave(key)

    def unfollow(self, key):
        self.requests[key].pop("follow", None)
        self.offer_seasons(key, "🔕 No more reminders.")

    def waiting_list(self):
        lines = []
        for entry in self.requests.values():
            note = (entry.get("wait") or entry.get("follow") or {}).get("note")
            if note:
                lines.append(f"• {short(entry['title'], 80)}: {note}")
        more = [f"…and {len(lines) - 20} more"] if len(lines) > 20 else []
        return ["", "🔔 Waiting for later", *lines[:20], *more] if lines else []

    def check_reminders(self):
        """Once a day for each title that waits."""
        if now().hour < REMIND_HOUR:
            return
        for key, entry in list(self.requests.items()):
            if not (entry.get("wait") or entry.get("follow")):
                continue
            if entry.get("checked") == today().isoformat():
                continue
            if time.monotonic() < self.retry.get(key, 0):
                continue
            if key in self.found and time.monotonic() < self.listed[key] + LIST_LIFE:
                continue  # the owner is picking a release
            try:
                self.check_reminder(key)
            except ApiError as error:
                log(f"Request {key}: dates not checked, will retry ({error})")
                self.retry[key] = time.monotonic() + 3600
                continue
            entry["checked"] = today().isoformat()
            self.store.save()

    def check_reminder(self, key):
        entry = self.requests[key]
        waiting, follow = entry.get("wait"), entry.get("follow")
        if waiting and waiting.get("snooze"):
            if read_date(waiting["snooze"]) <= today():
                self.send_reminder(key, "You asked me to remind you about this.")
            return
        before = waiting and waiting["text"]
        wait = waiting or {"approved": self.approved(entry)}
        step, text = self.plan(key, wait, follow)
        if follow and follow["over"]:
            entry.pop("follow")
        if step == "remind" or waiting and step in ("ask", "over"):
            later = "🔔 Keep waiting" if step == "ask" else "🔔 Remind me later"
            self.send_reminder(key, text, later)
        elif waiting and text != before:
            self.show_wait(key)

    def send_reminder(self, key, text, later="🔔 Remind me later"):
        """A new message, as Telegram doesn't notify about edited ones."""
        entry = self.requests[key]
        approved = self.approved(entry)
        self.found.pop(key, None)
        if entry.get("message_id"):
            body = {"chat_id": self.owner, "message_id": entry["message_id"],
                    "reply_markup": {"inline_keyboard": []}}
            try:
                self.telegram.call("POST", "/editMessageReplyMarkup", body=body)
            except ApiError as error:
                log(f"Request {key}: old buttons not removed ({error})")  # they do nothing anyway
        entry.update(message_id=None, photo=False)
        log(f"Request {key}: reminder")
        if approved:
            self.offer_search(key, f"🔔 {text}")
            return
        who = f"\n⏳ Requested by {entry['who']}." if entry.get("who") else ""
        entry.update(question=f"🔔 {text}{who}", later=later)
        self.show_question(key)

    def search(self, key, season=None, anyway=False):
        self.found.pop(key, None)
        where = f" {season_name(season)}" if season is not None else ""
        self.show(key, "searching", f"⏳ Approved. Searching{where}…")
        try:
            if season is None:
                releases = self.film_releases(key)
            else:
                releases = self.season_releases(key, season, anyway)
        except ApiError as error:
            self.offer_search(key, f"⚠️ The search didn't work ({error}).", "🔄 Search again")
            return
        if releases is None:
            return
        if not releases:
            self.offer_search(
                key,
                f"⚠️ No releases found{' for' + where if where else ''}. It may not be on the tracker "
                "yet, or today's searches may be used up.",
                "🔄 Search again",
            )
            return
        self.found[key] = (season, releases)
        self.listed[key] = time.monotonic()
        self.choose(key, 0)

    def film_releases(self, key):
        """None if there is nothing to search for; the owner has been told why."""
        tmdb = int(self.requests[key]["tmdb"])
        movies = self.wait_for(lambda: self.radarr.call("GET", "/api/v3/movie", {"tmdbId": tmdb}))
        if not movies:
            self.offer_search(key, "⚠️ Approved, but it hasn't reached Radarr.", "🔄 Try again")
            return None
        movie = movies[0]
        if movie.get("hasFile"):
            self.show(key, "done", "✅ Already in the library.")
            return None
        if self.radarr.call("GET", "/api/v3/queue/details", {"movieId": movie["id"]}):
            self.show(key, "downloading", "⬇️ Already downloading in Radarr.")
            return None
        log(f"Request {key}: searching")
        # Without a movieId, Radarr would fetch the tracker's whole feed instead.
        releases = self.radarr.call(
            "GET", "/api/v3/release", {"movieId": int(movie["id"])}, timeout=180
        )
        return usable_for_film(releases, movie["id"])

    def season_releases(self, key, season, anyway):
        """Like film_releases."""
        found = self.wait_for(lambda: self.find_season(key, season))
        name = season_name(season)
        if not found:
            self.offer_search(key, f"⚠️ Sonarr doesn't have {name} yet. Try again in a minute.")
            return None
        series_id, episodes = found
        if episodes["episodeFileCount"] >= episodes["totalEpisodeCount"]:
            self.offer_search(key, f"✅ {name} is already in the library.")
            return None
        queue = self.sonarr.call("GET", "/api/v3/queue/details", {"seriesId": series_id})
        downloading = sum(item.get("seasonNumber") == season for item in queue)
        if downloading and not anyway:
            self.show(
                key,
                "approved",
                f"⬇️ {name}: {downloading} episode{'s' if downloading > 1 else ''} "
                "already downloading in Sonarr.",
                [("🔍 Search anyway", "search", season, "anyway"), ("Back", "leave")],
            )
            return None
        log(f"Request {key}: searching season {season}")
        # Without both, Sonarr would fetch the tracker's whole feed instead.
        query = {"seriesId": int(series_id), "seasonNumber": int(season)}
        releases = self.sonarr.call("GET", "/api/v3/release", query, timeout=180)
        return usable_for_season(releases, series_id, season)

    def find_season(self, key, season):
        """Sonarr adds a show first and its episodes a little later; a search needs both."""
        entry = self.requests[key]
        for series in self.sonarr.call("GET", "/api/v3/series"):
            same = entry["tvdb"] and series.get("tvdbId") == entry["tvdb"]
            if same or series.get("tmdbId") == entry["tmdb"]:
                for candidate in series["seasons"]:
                    episodes = candidate.get("statistics") or {}
                    if candidate["seasonNumber"] == season and episodes.get("totalEpisodeCount"):
                        return series["id"], episodes
        return None

    def wait_for(self, find):
        """Seerr passes an approved title on in the background."""
        for attempt in range(ARRIVAL_WAIT // 2 + 1):
            if attempt:
                self.sleep(2)
            found = find()
            if found:
                return found
        return None

    def choose(self, key, start):
        if key not in self.found:
            self.expired(key)
            return
        season, releases = self.found[key]
        page = list(enumerate(releases))[start : start + PAGE_SIZE]
        buttons = [(button_label(i + 1, r), "get", i) for i, r in page if not r.get("sent")]
        following = start + PAGE_SIZE
        if following < len(releases):
            buttons.append((f"Show more ({len(releases) - following})", "more", following))
        elif start:
            buttons.append(("Back to the first ones", "more", 0))
        if season is None:
            buttons.append(("🔔 Remind me later", "remind"))
        buttons.append(("None of these" if season is None else "Back", "leave"))
        title = "Pick a release:" if season is None else f"{season_name(season)}. Pick a release:"
        # The title of the request goes in the same caption.
        heading = f"<b>{html.escape(self.requests[key]['title'])}</b>\n"
        text = describe_page(heading + title, page).removeprefix(heading)
        self.show(key, "choosing", text, buttons)

    def get(self, key, index):
        if key not in self.found:
            self.expired(key)
            return
        season, releases = self.found[key]
        release = releases[index]
        manager = self.manager(key)
        name = f"<i>{html.escape(short(release.get('title') or '', 150))}</i>"
        self.show(key, "sending", f"⏳ Sending to {manager.service}…\n{name}")
        try:
            manager.call(
                "POST",
                "/api/v3/release",
                body={"guid": release["guid"], "indexerId": release["indexerId"]},
                timeout=60,
            )
        except ApiError as error:
            if error.status == 404:
                self.expired(key)
            elif error.status == 409:
                self.show(
                    key,
                    "choosing",
                    "⚠️ Not downloaded: daily limit reached, or the tracker refused it.",
                    [("Back to the list", "more", 0), ("Leave it", "leave")],
                )
            else:
                self.unsure(key)
            return
        log(f"Request {key}: sent to {manager.service}")
        if season is None:
            self.found.pop(key, None)
            size = gigabytes(release.get("size") or 0)
            self.show(key, "downloading", f"⬇️ Downloading, {size}.\n{name}")
            return
        release["sent"] = True
        sent = self.requests[key].setdefault("sent", {}).setdefault(str(season), [])
        sent.append(covers(release) or "1 release")
        if release.get("fullSeason"):
            self.found.pop(key, None)
            self.offer_search(key, "")
        else:
            self.choose(key, index // PAGE_SIZE * PAGE_SIZE)

    def leave(self, key):
        self.found.pop(key, None)
        if self.requests[key]["type"] == "tv":
            self.offer_search(key, "")
            return
        self.show(
            key,
            "approved",
            "Nothing downloaded. The film stays in Radarr, approved.",
            [("🔍 Search again", "search"), ("🔔 Remind me later", "remind")],
        )

    def expired(self, key):
        self.found.pop(key, None)
        self.offer_search(key, "⚠️ That list is too old to download from.", "🔄 Search again")

    def unsure(self, key):
        self.found.pop(key, None)
        service = self.manager(key).service
        self.offer_search(
            key,
            f"⚠️ {service} didn't confirm the download, so it may have started. "
            f"Check {service} first.",
            "🔄 Search again",
        )

    def check_downloads(self):
        """Mark what has reached the library. Editing a message doesn't notify the owner."""
        for key, entry in list(self.requests.items()):
            if entry["state"] == "downloading":
                movies = self.radarr.call("GET", "/api/v3/movie", {"tmdbId": int(entry["tmdb"])})
                if movies and movies[0].get("hasFile"):
                    self.show(key, "done", "✅ Downloaded, in the library.")
            elif entry["state"] == "approved" and entry["type"] == "tv":
                # Not while a list is being picked from: a redraw would wipe it.
                if self.mark_filed(key):
                    self.offer_seasons(key, "")

    def mark_filed(self, key):
        entry = self.requests[key]
        news = False
        for season, parts in entry.get("sent", {}).items():
            filed = entry.setdefault("filed", {}).setdefault(season, [])
            waiting = [part for part in dict.fromkeys(parts) if part not in filed]
            found = self.find_season(key, int(season)) if waiting else None
            if not found:
                continue
            series_id, statistics = found
            episodes = self.sonarr.call(
                "GET", "/api/v3/episode", {"seriesId": series_id, "seasonNumber": int(season)}
            )
            have = {e["episodeNumber"] for e in episodes if e.get("hasFile")}
            whole = statistics["episodeFileCount"] >= max(statistics.get("episodeCount", 0), 1)
            for part in waiting:
                numbers = {int(number) for number in re.findall(r"E(\d+)", part)}
                if numbers <= have if numbers else whole:
                    filed.append(part)
                    news = True
        return news

    def manager(self, key):
        return self.sonarr if self.requests[key]["type"] == "tv" else self.radarr

    # Telegram

    def handle(self, update):
        source = update.get("callback_query") or update.get("message") or {}
        sender = (source.get("from") or {}).get("id")
        if sender != self.owner:
            log(f"Ignored a message from Telegram user {sender}")
            return
        if "callback_query" in update:
            self.tap(source)
        elif (source.get("chat") or {}).get("id") == self.owner:
            self.read(source.get("text") or "")

    def tap(self, callback):
        action, key, nonce, *extra = (callback.get("data") or "").split(":") + [""] * 2
        if action == "pick":
            current = bool(self.matches) and bool(nonce) and self.matches["nonce"] == nonce
        else:
            entry = self.requests.get(key)
            current = bool(entry) and bool(nonce) and entry.get("nonce") == nonce
        answer = {"callback_query_id": callback["id"]}
        if not current:
            answer["text"] = "That button is out of date."
        try:
            self.telegram.call("POST", "/answerCallbackQuery", body=answer)
        except ApiError as error:
            log(f"Tap not acknowledged ({error})")
        if not current:
            return
        if action == "pick":
            self.pick(int(extra[0]))
        elif action == "get":
            self.get(key, int(extra[0]))
        elif action == "more":
            self.choose(key, int(extra[0]))
        elif action == "search" and extra[0]:
            self.search(key, int(extra[0]), anyway=extra[1] == "anyway")
        elif action == "delay":
            self.remind(key, int(extra[0]))
        elif action == "snooze":
            self.snooze(key, int(extra[0]))
        elif action == "times":
            self.offer_times(key)
        elif action == "back":
            self.go_back(key)
        elif action in ("approve", "reject", "search", "leave", "remind", "unfollow"):
            getattr(self, action)(key)

    def updates(self, timeout):
        query = {
            "offset": self.store.data["offset"],
            "timeout": timeout,
            "allowed_updates": json.dumps(["message", "callback_query"]),
        }
        return self.telegram.call("GET", "/getUpdates", query, timeout=timeout + 10)["result"]

    # Running

    def recover(self):
        for key, entry in list(self.requests.items()):
            if entry["state"] == "new":
                del self.requests[key]
            elif entry["state"] == "searching":
                self.offer_search(key, "⚠️ The search was interrupted.", "🔄 Search again")
            elif entry["state"] == "sending":
                self.unsure(key)
            elif entry["state"] in ("pending", "approved") and not entry.get("ended"):
                self.add_remind_button(key)

    def add_remind_button(self, key):
        """For messages sent by a version without reminders."""
        entry = self.requests[key]
        actions = {row[0]["callback_data"].split(":")[0] for row in entry.get("buttons") or []}
        if not actions or actions & {"remind", "unfollow", "snooze", "delay"}:
            return
        button = {"text": "🔔 Remind me", "callback_data": f"remind:{key}:{entry['nonce']}"}
        entry["buttons"].insert(1 if entry["type"] == "movie" else len(entry["buttons"]), [button])
        entry["undelivered"] = True
        self.store.save()

    def check_seerr(self):
        for key, entry in list(self.requests.items()):
            if entry.get("undelivered"):
                self.deliver(key)
        try:
            self.sync()
        except ApiError as error:
            log(f"Seerr check failed ({error})")
            self.seerr_down_since = self.seerr_down_since or time.monotonic()
            down_for = time.monotonic() - self.seerr_down_since
            if down_for >= OUTAGE_ALERT_AFTER and not self.outage_told:
                self.say("⚠️ I can't reach Seerr, so new requests won't show up here.")
                self.outage_told = True
            return
        self.seerr_down_since = None
        if self.outage_told:
            self.say("✅ Seerr is back.")
            self.outage_told = False

    def step(self, timeout=LONG_POLL):
        for update in self.updates(timeout):
            # Saved first: after a crash a tap is lost, never repeated.
            self.store.data["offset"] = update["update_id"] + 1
            self.store.save()
            self.guarded(self.handle, update)

    def guarded(self, action, *args):
        try:
            action(*args)
            return True
        except ApiError as error:
            log(str(error))
        except Exception as error:
            # Only the place and the type: the text of an error could hold private data.
            place = "".join(traceback.format_tb(error.__traceback__))
            log(f"Unexpected {type(error).__name__}\n{place}")
        return False

    def run(self):
        log("Started")
        self.recover()
        next_check = 0
        while True:
            if time.monotonic() >= next_check:
                self.guarded(self.check_seerr)
                self.guarded(self.check_downloads)
                self.guarded(self.check_reminders)
                next_check = time.monotonic() + SEERR_INTERVAL
            # A full wait could run past the next check.
            until_check = math.ceil(next_check - time.monotonic())
            if not self.guarded(self.step, max(0, min(LONG_POLL, until_check))):
                self.sleep(10)


def setting(name, pattern):
    value = os.environ.get(name, "").strip()
    if not re.fullmatch(pattern, value):
        sys.exit(f"The setting {name} is missing or malformed")
    return value


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    token = setting("TELEGRAM_BOT_TOKEN", r"\d+:[\w-]+")
    telegram_url = os.environ.get("TELEGRAM_URL", "https://api.telegram.org")
    key = r"[\w=+/-]+"
    Bot(
        telegram=Api("Telegram", f"{telegram_url}/bot{token}"),
        seerr=Api("Seerr", setting("SEERR_URL", ADDRESS),
                  {"X-Api-Key": setting("SEERR_API_KEY", key)}),
        radarr=Api("Radarr", setting("RADARR_URL", ADDRESS),
                   {"X-Api-Key": setting("RADARR_API_KEY", key)}),
        sonarr=Api("Sonarr", setting("SONARR_URL", ADDRESS),
                   {"X-Api-Key": setting("SONARR_API_KEY", key)}),
        owner=int(setting("TELEGRAM_OWNER_ID", r"\d+")),
        store=Store(os.environ.get("STATE_FILE", "/data/state.json")),
    ).run()


if __name__ == "__main__":
    main()
