"""Pretend Telegram, Seerr, Radarr and Sonarr, so the bot can be tested without touching the real ones."""

import html
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

OWNER = 1000
TOKEN = "123:fake-telegram-token"
SEERR_KEY = "fake-seerr-key"
RADARR_KEY = "fake-radarr-key"
SONARR_KEY = "fake-sonarr-key"


def release(number, quality="WEBDL-1080p", rejected=False, allowed=True, movie=7):
    return {
        "guid": f"guid-{number}", "indexerId": 1, "indexer": "Paper Tracker", "title": f"Dune.Part.Two.{number}<x>",
        "quality": {"quality": {"name": quality}}, "size": number * 10**9, "seeders": 10 + number,
        "languages": [{"name": "Spanish"}, {"name": "English"}], "mappedMovieId": movie,
        "rejected": rejected, "rejections": ["Not wanted"] if rejected else [],
        "downloadAllowed": allowed,
    }


def season_release(number, episodes=(), season=1, series=3, **more):
    return {
        **release(number), "mappedMovieId": None, "mappedSeriesId": series,
        "mappedSeasonNumber": season, "seasonNumbers": [season], "fullSeason": not episodes,
        "mappedEpisodeNumbers": list(episodes), **more,
    }


class World:
    def __init__(self):
        self.calls = []
        self.updates = []
        self.messages = {}
        self.seerr = {}
        self.titles = {("movie", 693134): {"title": "Dune: Part Two", "releaseDate": "2024-02-27",
                                            "posterPath": "/dune.jpg"},
                       ("tv", 4588): {"name": "ER", "firstAirDate": "1994-09-19",
                                       "status": "Ended"}}
        self.air_days = {}
        self.search_results = [
            {"id": 693134, "mediaType": "movie", "title": "Dune: Part Two",
             "releaseDate": "2024-02-27"},
            {"id": 111, "mediaType": "movie", "title": "Dune", "releaseDate": "1984-12-14",
             "mediaInfo": {"status": 5}},
            {"id": 222, "mediaType": "person", "name": "Someone Famous"},
            {"id": 333, "mediaType": "movie", "title": "Dunes & <Sand>"},
            {"id": 4588, "mediaType": "tv", "name": "ER", "firstAirDate": "1994-09-19",
             "mediaInfo": {"status": 4}},
        ]
        self.searched = []
        self.new_request_status = 2
        self.deleted = []
        self.movies = {}
        self.queue = []
        self.releases = [release(n) for n in range(1, 8)]
        self.grabbed = []
        self.series = []
        self.season_queue = []
        self.season_releases = [season_release(1)]
        self.season_searches = []
        self.episodes_filed = set()
        self.sonarr_days = {}  # episode number -> its air day, if it isn't long ago
        self.history = []
        self.fail = {}
        self.bad_posters = False
        self.reaches_radarr = True
        self.unreachable = False  # Seerr can't add titles, so their requests fail
        self.known_shows = [{"tvdbId": 70761}]
        self.next_update = 1
        world = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def answer(self):
                url = urlparse(self.path)
                query = {k: v[0] for k, v in parse_qs(url.query).items()}
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if length else {}
                status, result = world.route(self.command, url.path, query, body, self.headers)
                data = json.dumps(result).encode()
                self.send_response(status)
                if status == 302:
                    self.send_header("Location", world.url + "/stolen")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_DELETE = answer

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def request(self, number, kind="movie", tmdb=693134, status=1, seasons=(1, 2)):
        self.seerr[number] = {
            "id": number, "type": kind, "status": status, "media": {"tmdbId": tmdb, "tvdbId": 70761},
            "requestedBy": {"displayName": "Ana"},
            "seasons": [{"seasonNumber": s} for s in seasons] if kind == "tv" else [],
        }

    def tap(self, label, sender=OWNER, message=None):
        message = message or max(self.messages)
        for row in self.messages[message]["reply_markup"]["inline_keyboard"]:
            for button in row:
                if label in button["text"]:
                    self.send_data(button["callback_data"], sender)
                    return button["callback_data"]
        raise AssertionError(f"No button {label!r}")

    def send_data(self, data, sender=OWNER):
        self.add_update({"callback_query": {"id": "c", "from": {"id": sender}, "data": data}})

    def add_update(self, update):
        self.updates.append({"update_id": self.next_update, **update})
        self.next_update += 1

    def count(self, method, path):
        return sum(c == (method, path) for c in self.calls)

    def route(self, method, path, query, body, headers):
        prefix = f"/bot{TOKEN}"
        name = path.removeprefix(prefix)
        self.calls.append((method, name))
        if (method, name) in self.fail:
            return self.fail[(method, name)]
        if path.startswith(prefix):
            return self.telegram(name, query, body)
        if headers.get("X-Api-Key") == SONARR_KEY and path.startswith("/api/v3"):
            return self.sonarr(method, path, query, body)
        key = RADARR_KEY if path.startswith("/api/v3") else SEERR_KEY
        if headers.get("X-Api-Key") != key:
            return 403, {}
        if path.startswith("/api/v3"):
            return self.radarr(method, path, query, body)
        return self.seerr_api(method, path, query, body)

    def telegram(self, name, query, body):
        if name == "/getUpdates":
            deadline = time.monotonic() + int(query["timeout"])
            while True:
                waiting = [u for u in self.updates if u["update_id"] >= int(query["offset"])]
                if waiting or time.monotonic() >= deadline:
                    return 200, {"result": waiting}
                time.sleep(0.02)
        if name == "/sendMessage":
            return self.keep_message(body)
        if name == "/sendPhoto":
            return self.keep_photo(body, body["photo"], body["caption"])
        if name == "/editMessageReplyMarkup":
            self.messages[body["message_id"]]["reply_markup"] = body["reply_markup"]
            return 200, {"result": True}
        if name.startswith("/editMessage"):
            old = self.messages.get(body["message_id"])
            if not old:
                return 400, {"description": "Bad Request: message to edit not found"}
            if name == "/editMessageMedia":
                media = body["media"]
                return self.keep_photo(body, media["media"], media["caption"])
            if ("photo" in old) != (name == "/editMessageCaption"):
                return 400, {"description": "Bad Request: there is no such text in the message"}
            if "photo" in old:
                return self.keep_photo(body, old["photo"], body["caption"])
            return self.keep_message(body)
        return 200, {"result": True}

    def keep_message(self, body):
        number = body.get("message_id") or len(self.messages) + 1
        self.messages[number] = body
        return 200, {"result": {"message_id": number}}

    def keep_photo(self, body, photo, caption):
        """Kept with its caption as "text", so tests read every message the same way."""
        if self.bad_posters:
            return 400, {"description": "Bad Request: failed to get HTTP URL content"}
        plain = html.unescape(re.sub(r"<[^>]+>", "", caption))
        if len(plain.encode("utf-16-le")) // 2 > 1024:
            return 400, {"description": "Bad Request: message caption is too long"}
        return self.keep_message({**body, "photo": photo, "text": caption})

    def seerr_api(self, method, path, query, body):
        parts = path.split("/")[3:]
        if len(parts) == 4:
            days = self.air_days[int(parts[3])]
            return 200, {"episodes": [{"episodeNumber": n, "airDate": day}
                                      for n, day in enumerate(days, 1)]}
        if parts[0] in ("movie", "tv"):
            requests = [r for r in self.seerr.values()
                        if (r["type"], r["media"]["tmdbId"]) == (parts[0], int(parts[1]))]
            title = self.titles[(parts[0], int(parts[1]))]
            return 200, {**title, "mediaInfo": {"requests": requests}}
        if parts[0] == "search":
            self.searched.append(query["query"])
            return 200, {"page": 1, "totalPages": 1, "results": self.search_results}
        if method == "POST" and len(parts) == 1:
            return self.make_request(body)
        if len(parts) == 1:
            wanted = {"pending": 1, "processing": 2, "failed": 4}[query["filter"]]
            return 200, {"results": [r for r in reversed(self.seerr.values()) if r["status"] == wanted]}
        request = self.seerr.get(int(parts[1]))
        if not request:
            return 404, {}
        if method == "DELETE":
            self.deleted.append(request["id"])
            del self.seerr[request["id"]]
            return 204, None
        if method == "POST":
            if request["status"] != (4 if parts[2] == "retry" else 1):
                return 409, {}
            request["status"] = 3 if parts[2] == "decline" else 2
            if request["status"] == 2 and self.unreachable:
                request["status"] = 4
            elif request["status"] == 2 and request["type"] == "movie" and self.reaches_radarr:
                self.movies[request["media"]["tmdbId"]] = {"id": 7, "hasFile": False}
        return 200, request

    def make_request(self, body):
        kind, tmdb = body["mediaType"], body["mediaId"]
        if any(r["type"] == kind and r["media"]["tmdbId"] == tmdb for r in self.seerr.values()):
            if kind == "tv":
                return 202, {"message": "No seasons available to request"}
            return 409, {"message": "Request for this media already exists."}
        number = max(self.seerr, default=0) + 1
        self.request(number, kind=kind, tmdb=tmdb, status=self.new_request_status)
        if kind == "movie" and self.new_request_status == 2 and self.reaches_radarr:
            self.movies[tmdb] = {"id": 7, "hasFile": False}
        return 201, self.seerr[number]

    def add_series(self, files=0, total=10, seasons=(1, 2)):
        self.series = [
            {"id": 9, "tvdbId": 1, "tmdbId": 1, "seasons": []},
            {"id": 3, "tvdbId": 70761, "tmdbId": 4588, "seasons": [
                {"seasonNumber": s,
                 "statistics": {"episodeFileCount": files, "episodeCount": total,
                                "totalEpisodeCount": total}}
                for s in seasons
            ]},
        ]

    def filed(self, number, episodes):
        """Sonarr sent release `number` and filed these episodes from it."""
        self.sent(number, episodes, "downloadFolderImported")
        self.episodes_filed.update(episodes)

    def sent(self, number, episodes, *results):
        """Sonarr's history of release `number`, newest first as Sonarr gives it."""
        for event in ("grabbed", *results):
            for n in episodes:
                data = {"guid": f"guid-{number}"} if event == "grabbed" else {}
                self.history.insert(0, {"episodeId": 500 + n, "downloadId": f"HASH{number}",
                                        "eventType": event, "data": data})

    def sonarr(self, method, path, query, body):
        if path == "/api/v3/series":
            return 200, self.series
        if path == "/api/v3/series/lookup":
            tvdb = int(query["term"].removeprefix("tvdb:"))
            return 200, [s for s in self.known_shows if s["tvdbId"] == tvdb]
        if path == "/api/v3/episode":
            return 200, [{"id": 500 + n, "episodeNumber": n, "hasFile": n in self.episodes_filed,
                          "airDate": day,
                          "airDateUtc": day and f"{day}T20:00:00Z"}
                         for n in range(1, 11)
                         for day in [self.sonarr_days.get(n, "1994-09-19")]]
        if path == "/api/v3/history/series":
            assert query == {"seriesId": "3", "seasonNumber": "1"} or not self.history
            return 200, self.history
        if path == "/api/v3/queue/details":
            assert query["seriesId"] == "3"
            return 200, self.season_queue
        if method == "GET":
            assert query["seriesId"] == "3"
            self.season_searches.append(int(query["seasonNumber"]))
            return 200, self.season_releases
        self.grabbed.append(body)
        return 200, body

    def radarr(self, method, path, query, body):
        if path == "/api/v3/movie":
            movie = self.movies.get(int(query["tmdbId"]))
            return 200, [movie] if movie else []
        if path == "/api/v3/queue/details":
            return 200, self.queue
        if method == "GET":
            assert query["movieId"] == "7"
            return 200, self.releases
        self.grabbed.append(body)
        return 200, body
