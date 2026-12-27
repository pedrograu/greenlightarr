"""Titles looked up in Seerr from the chat, and requested with a tap."""

import html
import secrets

from .api import ApiError, log
from .chat import short
from .requests import APPROVED, FAILED, PENDING, refusal

MATCHES = 8

# What Seerr knows of a title, from its mediaInfo.status. Unknown ones can be requested.
IN_LIBRARY = {2: ("⏳", "Requested"), 3: ("⏳", "Requested"), 4: ("🟡", "Partly in the library"),
              5: ("✅", "In the library"), 6: ("⛔", "Blocklisted")}
REQUESTED = (2, 3)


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
        failed = self.failed(results)
        nonce = secrets.token_hex(4)
        lines, buttons = [f"Found in Seerr for “{html.escape(query)}”:"], []
        for index, result in enumerate(results):
            kind = "🎬" if result["mediaType"] == "movie" else "📺"
            name = match_name(result)
            mark, note = IN_LIBRARY.get((result.get("mediaInfo") or {}).get("status"), ("➕", ""))
            blocked = (result["mediaType"], result["id"]) in failed
            if blocked:
                mark, note = "🔴", "Its request failed"
            lines.append(
                f"{mark} {kind} <b>{html.escape(name)}</b>" + (f" · {note}" if note else "")
            )
            if blocked or requestable(result):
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

    def failed(self, results):
        """Titles whose request failed, as the search shows them as requested like any other."""
        if not any((r.get("mediaInfo") or {}).get("status") in REQUESTED for r in results):
            return set()
        try:
            requests = self.requests.list_requests("failed")
        except ApiError as error:
            log(f"Failed requests not checked ({error})")
            return set()
        return {(r["type"], r["media"]["tmdbId"]) for r in requests if not r.get("is4k")}

    def blocker(self, match):
        """The failed request that keeps a title from being requested, if that's the reason."""
        try:
            details = self.seerr.call("GET", f"/api/v1/{match['type']}/{int(match['tmdb'])}")
        except ApiError as error:
            log(f"Earlier requests not checked ({error})")
            return None
        requests = [r for r in (details.get("mediaInfo") or {}).get("requests") or []
                    if not r.get("is4k")]
        active = [r for r in requests if r["status"] in (PENDING, APPROVED)]
        taken = {s["seasonNumber"] for r in active for s in r.get("seasons") or []}
        for request in requests:
            seasons = {s["seasonNumber"] for s in request.get("seasons") or []}
            if request["status"] == FAILED and (not active or seasons - taken):
                return request["id"]
        return None

    def tell_blocked(self, message_id, match, otherwise):
        number = self.blocker(match)
        if number is None:
            self.tell_match(message_id, match, otherwise)
            return
        text = ("🔴 <b>An earlier request failed</b>\nIt blocks a new one.\n"
                "👉 Delete it, then request the title again.")
        self.offer_clear(message_id, match, number, text)

    def offer_clear(self, message_id, match, number, text):
        nonce = secrets.token_hex(4)
        data = f"clear:matches:{nonce}:{number}"
        button = {"text": "🗑️ Delete old request", "callback_data": data}
        message_id = self.tell_match(message_id, match, text, [[button]])
        self.matches = {"nonce": nonce, "message_id": message_id, "results": [match]}

    def clear(self, number):
        [match], message_id = self.matches["results"], self.matches["message_id"]
        self.matches = None
        try:
            deleted = self.requests.delete_failed(number)
        except ApiError as error:
            self.offer_clear(message_id, match, number, refusal(error))
            return
        self.tell_match(message_id, match, (
            "✅ <b>Old request deleted</b>\n👉 Tap 🔍 Search to request the title again." if deleted
            else "⏳ <b>That request goes on</b>\nIt isn't a failed one now, so it wasn't deleted."
        ))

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
                self.tell_blocked(message_id, match, "⏳ <b>Already requested in Seerr</b>")
                return
            if error.status == 403:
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
            self.tell_blocked(message_id, match, "✅ <b>Nothing left to request in Seerr</b>")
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

    def tell_match(self, message_id, match, text, buttons=()):
        """Returns the message's ID, which is another if the owner had deleted it."""
        message = {
            "text": f"<b>{html.escape(match['name'])}</b>\n{text}",
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
            "reply_markup": {"inline_keyboard": list(buttons)},
        }
        return message_id if self.chat.edit(message_id, message) else self.chat.send(message)
