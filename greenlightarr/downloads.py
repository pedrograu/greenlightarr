"""Searching Radarr and Sonarr, sending the release the owner picks, and watching it arrive."""

import html
import re
import time

from .api import ApiError, log
from .dates import season_name
from .releases import (
    button_label, covers, facts, gigabytes, on_disk, usable_for_film, usable_for_season, warnings,
)
from .requests import LATER, READY

ARRIVAL_WAIT = 60
PAGE_SIZE = 5
LIST_LIFE = 1800  # Radarr and Sonarr forget a search after about this long


class Downloads:
    def __init__(self, radarr, sonarr, chat, requests, store, sleep=time.sleep):
        self.radarr, self.sonarr = radarr, sonarr
        self.chat, self.requests, self.sleep = chat, requests, sleep
        self.entries = store.data["requests"]
        self.found = {}  # request id -> (season or None, releases); Radarr and Sonarr forget them too
        self.listed = {}  # request id -> when its releases were found

    def approve(self, key):
        """Approving a film, or a single season, searches for it straight away."""
        if not self.requests.decide(key, "approve"):
            return
        seasons = self.entries[key].get("seasons")
        if seasons is None:
            self.search(key)
        elif len(seasons) == 1:
            self.search(key, seasons[0])
        else:
            self.requests.offer_seasons(key)

    def search(self, key, season=None, anyway=False):
        self.found.pop(key, None)
        where = f" {season_name(season)}" if season is not None else ""
        self.chat.show(key, "searching", f"⏳ <b>Searching{where}…</b>")
        try:
            if season is None:
                releases = self.film_releases(key)
            else:
                releases = self.season_releases(key, season, anyway)
        except ApiError as error:
            self.offer_again(
                key, season, f"🔴 <b>The search didn't work</b>\n{error}.\n👉 Search again."
            )
            return
        if releases is None:
            return
        if not releases:
            self.nothing_found(key, season)
            return
        self.found[key] = (season, releases)
        self.listed[key] = time.monotonic()
        self.choose(key, 0)

    def offer_again(self, key, season, text, label="🔄 Search again"):
        """After a search that led nowhere. The season isn't known if its list was lost."""
        if season is None and self.entries[key]["type"] == "tv":
            self.requests.offer_seasons(key, text)
            return
        again = (label, "search") if season is None else (label, "search", season)
        self.chat.show(key, "approved", text, [LATER, again, *self.way_back(key)])

    def way_back(self, key):
        """To the other seasons, or to what was sent from this list."""
        entry = self.entries[key]
        if entry["type"] == "tv" and (len(entry["seasons"]) > 1 or entry.get("sent")):
            return [("Back", "leave")]
        return []

    def nothing_found(self, key, season):
        where = f"{season_name(season)} · " if season is not None else ""
        self.offer_again(
            key,
            season,
            f"🔴 <b>{where}No releases found</b>\nNot on the tracker yet, or today's searches are "
            "used up.\n👉 Try again tomorrow.",
        )

    def film_releases(self, key):
        """None if there is nothing to search for; the owner has been told why."""
        tmdb = int(self.entries[key]["tmdb"])
        movies = self.wait_for(lambda: self.radarr.call("GET", "/api/v3/movie", {"tmdbId": tmdb}))
        if not movies:
            self.not_arrived(key)
            return None
        movie = movies[0]
        if movie.get("hasFile"):
            self.chat.show(key, "done", READY)
            return None
        if self.radarr.call("GET", "/api/v3/queue/details", {"movieId": movie["id"]}):
            self.chat.show(key, "downloading", "⏳ <b>Downloading</b>")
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
            self.not_arrived(key, season)
            return None
        series_id, episodes = found
        if episodes["episodeFileCount"] >= episodes["totalEpisodeCount"]:
            self.requests.offer_seasons(key, f"✅ <b>{name} is in the library</b>")
            return None
        queue = self.sonarr.call("GET", "/api/v3/queue/details", {"seriesId": series_id})
        downloading = sum(item.get("seasonNumber") == season for item in queue)
        if downloading and not anyway:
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
        owned = on_disk(
            self.sonarr.call("GET", "/api/v3/history/series", query),
            self.sonarr.call("GET", "/api/v3/episode", query),
        )
        log(f"Request {key}: searching season {season}")
        # Without both filters, Sonarr would fetch the tracker's whole feed instead.
        releases = self.sonarr.call("GET", "/api/v3/release", query, timeout=180)
        for release in releases:
            release["on_disk"] = release["guid"] in owned
        return usable_for_season(releases, series_id, season)

    def not_arrived(self, key, season=None):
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

    def choose(self, key, start):
        if key not in self.found:
            self.expired(key)
            return
        season, releases = self.found[key]
        page = list(enumerate(releases))[start : start + PAGE_SIZE]
        offered = [(i, r) for i, r in page if not (r.get("sent") or r.get("on_disk"))]
        buttons = [(button_label(r, best=i == 0), "get", i) for i, r in offered]
        following = start + PAGE_SIZE
        if following < len(releases):
            buttons.append((f"Show more ({len(releases) - following})", "more", following))
        elif start:
            buttons.append(("Back to the first ones", "more", 0))
        buttons += [LATER, *self.way_back(key)]
        where = f"{season_name(season)} · " if season is not None else ""
        lines = [f"🔵 <b>{where}Pick a release</b>"]
        notes = [f"✅ {facts(r)}" for _, r in page if r.get("on_disk")]
        notes += [f"⬇️ {facts(r)}" for _, r in page if r.get("sent")]
        notes += warnings([r for _, r in offered])
        self.chat.show(key, "choosing", "\n".join(lines + [html.escape(n) for n in notes]), buttons)

    def get(self, key, index):
        if key not in self.found:
            self.expired(key)
            return
        season, releases = self.found[key]
        release = releases[index]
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
                self.chat.show(
                    key,
                    "choosing",
                    "🔴 <b>Not downloaded</b>\nDaily limit reached, or the tracker refused it.\n"
                    "👉 Pick another release, or try again tomorrow.",
                    [("Back to the list", "more", 0), LATER],
                )
            else:
                self.unsure(key, season)
            return
        log(f"Request {key}: sent to {manager.service}")
        if season is None:
            self.found.pop(key, None)
            size = gigabytes(release.get("size") or 0)
            self.chat.show(key, "downloading", f"⏳ <b>Downloading</b> · {size}")
            return
        release["sent"] = True
        sent = self.entries[key].setdefault("sent", {}).setdefault(str(season), [])
        sent.append(covers(release) or "1 release")
        if release.get("fullSeason"):
            self.found.pop(key, None)
            self.requests.offer_seasons(key)
        else:
            self.choose(key, index // PAGE_SIZE * PAGE_SIZE)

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
            if entry["state"] == "downloading":
                movies = self.radarr.call("GET", "/api/v3/movie", {"tmdbId": int(entry["tmdb"])})
                if movies and movies[0].get("hasFile"):
                    self.chat.show(key, "done", READY)
            elif entry["state"] == "approved" and entry["type"] == "tv":
                # Not while a list is being picked from: a redraw would wipe it.
                if self.mark_filed(key):
                    self.requests.offer_seasons(key)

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
        return self.sonarr if self.entries[key]["type"] == "tv" else self.radarr
