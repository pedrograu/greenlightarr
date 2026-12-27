"""Searching Radarr and Sonarr, sending the release the owner picks, and watching it arrive."""

import html
import re
import time

from .api import ApiError, log
from .chat import short
from .dates import episode_list, episode_names, has_aired, next_dates, read_date, season_name
from .releases import (
    button_label, covers, describe_page, downloaded, episode_numbers, facts, gigabytes,
    usable_for_film, usable_for_season,
)
from .requests import APPROVED, FAILED, LATER, PENDING, READY

ARRIVAL_WAIT = 60
PAGE_SIZE = 5
LIST_LIFE = 1800  # Radarr and Sonarr forget a search after about this long


class Downloads:
    def __init__(self, radarr, sonarr, chat, requests, store, sleep=time.sleep):
        self.radarr, self.sonarr = radarr, sonarr
        self.chat, self.requests, self.sleep = chat, requests, sleep
        self.entries = store.data["requests"]
        # request id -> its season (None for a film), releases, episodes on disk and missing ones.
        self.found = {}  # Radarr and Sonarr forget them too
        self.listed = {}  # request id -> when its releases were found

    def approve(self, key):
        if self.requests.decide(key, "approve"):
            self.start(key)

    def retry(self, key):
        if self.requests.retry(key):
            self.start(key)

    def start(self, key):
        """Approving a film, or a single season, searches for it straight away."""
        seasons = self.entries[key].get("seasons")
        if seasons is None:
            self.search(key)
        elif len(seasons) == 1:
            self.search(key, seasons[0])
        else:
            self.requests.offer_seasons(key)

    def search(self, key, season=None, skip=""):
        """`skip` goes past a check: "other" if every episode is on disk, "anyway" also if something
        is downloading. "another" is for a film that is, and may be stuck."""
        self.found.pop(key, None)
        self.entries[key].pop("lead", None)
        where = f" {season_name(season)}" if season is not None else ""
        self.chat.show(key, "searching", f"⏳ <b>Searching{where}…</b>")
        try:
            if season is None:
                found = self.film_releases(key, skip)
            else:
                found = self.season_releases(key, season, skip)
        except ApiError as error:
            self.offer_again(
                key, season, f"🔴 <b>The search didn't work</b>\n{error}.\n👉 Search again."
            )
            return
        if found is None:
            return
        self.found[key] = {"season": season, "have": set(), "missing": set(), **found}
        self.listed[key] = time.monotonic()
        self.choose(key, 0, other=skip == "other")

    def offer_again(self, key, season, text, label="🔄 Search again", more=()):
        """After a search that led nowhere. The season isn't known if its list was lost."""
        if season is None and self.entries[key]["type"] == "tv":
            self.requests.offer_seasons(key, text)
            return
        again = (label, "search") if season is None else (label, "search", season)
        self.chat.show(key, "approved", text, [LATER, again, *more, *self.way_back(key)])

    def way_back(self, key):
        """To the other seasons, or to what is downloading."""
        entry = self.entries[key]
        if entry.get("grabbed") == "sent":
            return [("Keep waiting", "keep")]
        if entry["type"] == "tv" and (len(entry["seasons"]) > 1 or entry.get("sent")):
            return [("Back", "leave")]
        return []

    def nothing_found(self, key, season, more=()):
        where = f"{season_name(season)} · " if season is not None else ""
        self.offer_again(
            key,
            season,
            "\n".join([
                f"🔴 <b>{where}No releases found</b>",
                *self.episode_lines(self.found[key]),
                "Not on the tracker yet, or today's searches are used up.",
                "👉 Try again tomorrow.",
            ]),
            more=more,
        )

    def episode_lines(self, found):
        """What is on disk and what isn't."""
        groups = (("✅", found["have"]), ("🆕", found["missing"]))
        return [f"{mark} {short(episode_list(some), 100)}" for mark, some in groups if some]

    def film_releases(self, key, skip):
        """None if there is nothing to search for; the owner has been told why."""
        tmdb = int(self.entries[key]["tmdb"])
        movies = self.arrival(
            key, None, lambda: self.radarr.call("GET", "/api/v3/movie", {"tmdbId": tmdb})
        )
        if not movies:
            return None
        movie = movies[0]
        if movie.get("hasFile"):
            self.chat.show(key, "done", READY)
            return None
        queue = self.radarr.call("GET", "/api/v3/queue/details", {"movieId": movie["id"]})
        if queue and skip == "another":
            self.still_queued(key, queue)
            return None
        if queue and skip != "anyway":
            size = queue[0].get("size")
            self.downloading(key, gigabytes(size) if size else "")
            return None
        if not queue and self.entries[key].get("grabbed"):
            self.entries[key]["grabbed"] = "unsure"  # Radarr takes a moment to list a download
        log(f"Request {key}: searching")
        # Without a movieId, Radarr would fetch the tracker's whole feed instead.
        releases = self.radarr.call(
            "GET", "/api/v3/release", {"movieId": int(movie["id"])}, timeout=180
        )
        return {"releases": usable_for_film(releases, movie["id"])}

    def season_releases(self, key, season, skip):
        """Like film_releases."""
        found = self.arrival(key, season, lambda: self.find_season(key, season))
        name = season_name(season)
        if not found:
            return None
        series_id = found[0]
        episodes = self.episodes(series_id, season)
        have = {e["episodeNumber"] for e in episodes if e.get("hasFile")}
        missing = {e["episodeNumber"] for e in episodes if has_aired(e)} - have
        if not missing and not skip and self.nothing_missing(key, season, episodes, have):
            return None
        queue = self.sonarr.call("GET", "/api/v3/queue/details", {"seriesId": series_id})
        downloading = sum(item.get("seasonNumber") == season for item in queue)
        if downloading and skip != "anyway":
            self.chat.show(
                key,
                "approved",
                f"⏳ <b>{name} · Downloading</b>\n"
                f"{downloading} episode{'s' if downloading > 1 else ''} already in Sonarr's queue.",
                [("🔍 Search anyway", "search", season, "anyway"), ("Back", "leave")],
            )
            return None
        query = {"seriesId": int(series_id), "seasonNumber": int(season)}
        # Before the search, so that a failure here doesn't waste one.
        had = downloaded(self.sonarr.call("GET", "/api/v3/history/series", query), episodes)
        log(f"Request {key}: searching season {season}")
        # Without both filters, Sonarr would fetch the tracker's whole feed instead.
        releases = self.sonarr.call("GET", "/api/v3/release", query, timeout=180)
        for release in releases:
            release["had"] = release["guid"] in had
        return {
            "releases": usable_for_season(releases, series_id, season),
            "have": have, "missing": missing,
        }

    def nothing_missing(self, key, season, episodes, have):
        """Say so without a search. False if Sonarr knows too little to tell."""
        entry = self.entries[key]
        ahead = [e for e in episodes if not e.get("hasFile")]
        days = [(read_date(e.get("airDate") or e.get("airDateUtc")), season, e["episodeNumber"])
                for e in ahead]
        first = min((day for day, *_ in days if day), default=None)
        if not have and not first:
            return False
        if have:
            title = "✅ <b>You have every episode" + (" so far</b>" if ahead else "</b>")
            search = ("🔁 Other versions", "search", season, "other")
        else:
            title = "⏳ <b>Not out yet</b>"
            search = ("🔍 Search anyway", "search", season, "anyway")
        lines = [title]
        only_season = len(entry["seasons"]) == 1
        if not only_season:
            lines.append(season_name(season))
        if first:
            names = episode_names([e for e in days if e[0] == first], only_season)
            dates = next_dates(names, first)
            lines.append(dates if entry.get("follow") else dates.split("\n")[0])
        elif ahead:
            lines.append("📅 No date yet for the next episode")
        self.chat.show(
            key,
            "approved",
            "\n".join(lines),
            [search, *self.requests.reminder_button(entry), *self.way_back(key)],
        )
        return True

    def episodes(self, series_id, season):
        query = {"seriesId": int(series_id), "seasonNumber": int(season)}
        return self.sonarr.call("GET", "/api/v3/episode", query)

    def on_file(self, key, season):
        """The numbers of the episodes on disk. None are if Sonarr doesn't have the season."""
        found = self.find_season(key, season)
        episodes = self.episodes(found[0], season) if found else []
        return {e["episodeNumber"] for e in episodes if e.get("hasFile")}

    def downloading(self, key, size=""):
        entry = self.entries[key]
        entry.update(grabbed="sent", size=size or entry.get("size", ""))
        text = " · ".join(filter(None, ["⏳ <b>Downloading</b>", entry["size"]]))
        self.chat.show(key, "downloading", text, [("🔍 Pick another", "another")])

    def still_queued(self, key, queue):
        """Still watched, as it may arrive in the end."""
        self.entries[key]["grabbed"] = "sent"
        reasons = []
        for item in queue:
            reasons.append(item.get("errorMessage"))
            for status in item.get("statusMessages") or []:
                reasons += status.get("messages") or []
        reasons = list(filter(None, reasons))
        lines = ["🔴 <b>Still in Radarr's queue</b>"]
        if reasons:
            lines.append(f"Radarr says: {html.escape(short(reasons[0], 200))}")
        lines.append("👉 Wait, or pick another release.")
        self.chat.show(
            key,
            "downloading",
            "\n".join(lines),
            [("🔍 Search anyway", "search", "", "anyway"), ("Keep waiting", "keep")],
        )

    def arrival(self, key, season, find):
        """What Seerr passed on, in Radarr or Sonarr. None if it isn't there and the owner knows."""
        try:
            found = self.wait_for(find)
        except ApiError:
            # If the service is down, Seerr couldn't reach it either.
            if self.requests.status(key) != FAILED:
                raise
            self.requests.show_failed(key)
            return None
        if not found:
            status = self.requests.status(key)
            if status in (PENDING, APPROVED):
                self.not_arrived(key, season)
            else:
                self.requests.show_ended(key, status)
        return found

    def not_arrived(self, key, season):
        """Seerr may only be slow."""
        what = season_name(season) if season is not None else "It"
        self.offer_again(
            key,
            season,
            f"⏳ <b>Not in {self.manager(key).service} yet</b>\n{what} hasn't arrived from Seerr.\n"
            "👉 Try again in a minute.",
            "🔄 Try again",
        )

    def find_season(self, key, season):
        """Sonarr adds a show first and its episodes a little later; a search needs both."""
        entry = self.entries[key]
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

    def choose(self, key, start, other=False):
        """`other` lists the releases that bring nothing new, for whoever wants another version."""
        if key not in self.found:
            self.expired(key)
            return
        found = self.found[key]
        season = found["season"]
        new, others = self.offered(found)
        other = season is not None and (other or not new and not found["missing"])
        rows = others if other else new
        if other and not rows and found["releases"]:
            self.no_other_versions(key, found, new)
            return
        covered = short(episode_list(found["have"] | self.coming(found)), 25)
        label = f"🔁 Other versions of {covered}" if covered else "🔁 Other versions"
        versions = [(label, "more", 0, "other")] if others else []
        if not rows:
            self.nothing_found(key, season, [] if other else versions)
            return
        start = start if start < len(rows) else 0
        found["view"] = start, other
        where = f"{season_name(season)} · " if season is not None else ""
        sent = [r for r in found["releases"] if r.get("sent")]
        heading = "\n".join([
            f"🔵 <b>{where}{'Other versions' if other else 'Pick a release'}</b>",
            *self.episode_lines(found),
            *[f"⬇️ {html.escape(short(facts(r), 60))}" for r in sent[-PAGE_SIZE:]],
        ])
        page = [(n + 1, *rows[n]) for n in range(start, min(start + PAGE_SIZE, len(rows)))]
        text, shown = describe_page(
            heading, [(n, r) for n, _, r in page], lambda text: self.chat.fits(key, text),
            stars=not other,
        )
        buttons = [
            (button_label(n, r, stars=not other), "get", i) for n, i, r in page[:shown]
        ]
        following = start + shown
        view = ["other"] if other else []
        if following < len(rows):
            buttons.append((f"Show more ({len(rows) - following})", "more", following, *view))
        elif start:
            buttons.append(("Back to the first ones", "more", 0, *view))
        if other and new:
            buttons.append(("Back to the new ones", "more", 0))
        buttons += [*([] if other else versions), LATER, *self.way_back(key)]
        self.chat.show(key, "choosing", text, buttons)

    def no_other_versions(self, key, found, new):
        lines = ["✅ <b>No other versions</b>"]
        if len(self.entries[key]["seasons"]) > 1:
            lines.append(season_name(found["season"]))
        back = ("more", 0) if new or found["missing"] else ("leave",)
        self.chat.show(
            key, "approved", "\n".join(lines + self.episode_lines(found)), [("Back", *back)]
        )

    def coming(self, found):
        """The episodes sent from this list."""
        return {n for r in found["releases"] if r.get("sent") for n in episode_numbers(r)}

    def offered(self, found):
        """The releases that can still be picked, by whether they bring an episode not on disk.

        Not the ones downloaded before, even if another has replaced them."""
        coming = self.coming(found)
        new, others = [], []
        for index, release in enumerate(found["releases"]):
            if release.get("sent") or release.get("had"):
                continue
            episodes = set(episode_numbers(release))
            brings = episodes - found["have"] if episodes else found["missing"]
            is_new = found["season"] is None or brings - coming
            (new if is_new else others).append((index, release))
        return new, others

    def get(self, key, index):
        if key not in self.found:
            self.expired(key)
            return
        found = self.found[key]
        season = found["season"]
        release = found["releases"][index]
        manager = self.manager(key)
        self.chat.show(key, "sending", f"⏳ <b>Sending to {manager.service}…</b>")
        try:
            manager.call(
                "POST",
                "/api/v3/release",
                body={"guid": release["guid"], "indexerId": release["indexerId"]},
                timeout=60,
            )
        except ApiError as error:
            if error.status == 404:
                self.expired(key, season)
            elif error.status == 409:
                start, other = found["view"]
                view = ["other"] if other else []
                self.chat.show(
                    key,
                    "choosing",
                    "🔴 <b>Not downloaded</b>\nDaily limit reached, or the tracker refused it.\n"
                    "👉 Pick another release, or try again tomorrow.",
                    [("Back to the list", "more", start, *view), LATER],
                )
            else:
                self.unsure(key, season)
            return
        log(f"Request {key}: sent to {manager.service}")
        if season is None:
            self.found.pop(key, None)
            self.downloading(key, gigabytes(release.get("size") or 0))
            return
        release["sent"] = True
        sent = self.entries[key].setdefault("sent", {}).setdefault(str(season), [])
        sent.append(covers(release) or "1 release")
        start, other = found["view"]
        if release.get("fullSeason") or not self.offered(found)[other]:
            self.found.pop(key, None)
            self.requests.offer_seasons(key)
        else:
            self.choose(key, start, other)

    def leave(self, key):
        self.found.pop(key, None)
        self.requests.show_left(key)

    def expired(self, key, season=None):
        self.found.pop(key, None)
        self.offer_again(
            key,
            season,
            f"🔴 <b>That list is too old</b>\n{self.manager(key).service} has forgotten it.\n"
            "👉 Search again.",
        )

    def unsure(self, key, season=None):
        self.found.pop(key, None)
        service = self.manager(key).service
        if self.entries[key]["type"] == "movie":
            self.entries[key]["grabbed"] = "unsure"
        self.offer_again(
            key,
            season,
            f"🔴 <b>The download isn't confirmed</b>\n{service} didn't answer, so it may have "
            f"started.\n👉 Check {service} before you search again.",
        )

    def interrupted(self, key):
        self.offer_again(
            key, None, "🔴 <b>The search was interrupted</b>\nThe bot restarted.\n👉 Search again."
        )

    def check(self):
        """Mark what has reached the library. Editing a message doesn't notify the owner."""
        for key, entry in list(self.entries.items()):
            # A download goes on while the owner looks for another release.
            watched = entry.get("grabbed") and entry["state"] in ("approved", "waiting", "choosing")
            if entry["state"] == "downloading" or watched:
                movies = self.radarr.call("GET", "/api/v3/movie", {"tmdbId": int(entry["tmdb"])})
                if movies and movies[0].get("hasFile"):
                    self.found.pop(key, None)
                    self.chat.show(key, "done", READY)
            elif entry["state"] == "approved" and entry["type"] == "tv":
                # Not while a list is being picked from: a redraw would wipe it.
                if self.mark_filed(key):
                    # The same as before, unless it was the list of what is downloading.
                    self.requests.offer_seasons(key, *(entry.get("lead") or []))

    def mark_filed(self, key):
        entry = self.entries[key]
        news = False
        for season, parts in entry.get("sent", {}).items():
            filed = entry.setdefault("filed", {}).setdefault(season, [])
            waiting = [part for part in dict.fromkeys(parts) if part not in filed]
            found = self.find_season(key, int(season)) if waiting else None
            if not found:
                continue
            series_id, statistics = found
            episodes = self.episodes(series_id, season)
            have = {e["episodeNumber"] for e in episodes if e.get("hasFile")}
            whole = statistics["episodeFileCount"] >= max(statistics.get("episodeCount", 0), 1)
            for part in waiting:
                numbers = {int(number) for number in re.findall(r"E(\d+)", part)}
                if numbers <= have if numbers else whole:
                    filed.append(part)
                    news = True
        return news

    def manager(self, key):
        return self.sonarr if self.entries[key]["type"] == "tv" else self.radarr
