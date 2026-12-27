"""Titles looked up in Seerr from the chat, and requested with a tap."""

import html
import secrets

from .api import ApiError, log
from .chat import short
from .requests import PENDING

MATCHES = 8

# What Seerr knows of a title, from its mediaInfo.status. Unknown ones can be requested.
IN_LIBRARY = {2: ("⏳", "Requested"), 3: ("⏳", "Requested"), 4: ("🟡", "Partly in the library"),
              5: ("✅", "In the library"), 6: ("⛔", "Blocklisted")}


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


class Lookup:
    def __init__(self, seerr, chat, requests):
        self.seerr, self.chat, self.requests = seerr, chat, requests
        self.matches = None  # the latest titles found in Seerr, with their nonce and message

    def look_up(self, query):
        """Seerr searches TMDB, not the indexers, so this costs nothing."""
        try:
            found = self.seerr.call("GET", "/api/v1/search", {"query": query, "page": 1})
        except ApiError as error:
            self.chat.say(f"🔴 The search in Seerr didn't work ({error}).")
            return
        results = [
            r for r in (found or {}).get("results") or [] if r.get("mediaType") in ("movie", "tv")
        ][:MATCHES]
        if not results:
            self.chat.say(f"Nothing in Seerr matches “{query}”.")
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
        message_id = self.chat.send({
            "text": "\n".join(lines),
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
            "reply_markup": {"inline_keyboard": buttons},
        })
        self.matches = {
            "nonce": nonce,
            "message_id": message_id,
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
                problem = "⏳ <b>Already requested in Seerr</b>"
            elif error.status == 403:
                problem = (
                    "🔴 <b>Seerr refused it</b>\nA request limit, a blocked title or a missing "
                    "permission.\n👉 Check it in Seerr."
                )
            elif error.status is None:
                problem = (
                    "🔴 <b>Seerr didn't answer</b>\nThe request may have gone through.\n"
                    "👉 If it did, it shows up here soon."
                )
            else:
                problem = (
                    f"🔴 <b>The request didn't work</b>\n{error}.\n👉 Search for the title again."
                )
            self.tell_match(message_id, match, problem)
            return
        if not isinstance(request, dict) or "id" not in request:
            # Seerr answers like this when every season is already requested.
            self.tell_match(message_id, match, "✅ <b>Nothing left to request in Seerr</b>")
            return
        request.setdefault("type", match["type"])
        request["media"] = {"tmdbId": match["tmdb"], **(request.get("media") or {})}
        key = self.requests.add(request)
        self.requests.entries[key]["message_id"] = message_id
        log(f"Request {key}: made from Telegram")
        if request.get("status") == PENDING:
            self.requests.ask(key, request)
        else:
            self.requests.offer_search(key, self.requests.with_dates(key, "🔵 <b>Requested</b>"))

    def tell_match(self, message_id, match, text):
        message = {
            "text": f"<b>{html.escape(match['name'])}</b>\n{text}",
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
            "reply_markup": {"inline_keyboard": []},
        }
        if not self.chat.edit(message_id, message):
            self.chat.send(message)
