"""Requests in Seerr: new ones, the decision on each, and the question it leaves on screen."""

import html

from .api import ApiError, log
from .dates import film_dates, has_ended, season_name, show_dates

PENDING, APPROVED, DECLINED, FAILED, COMPLETED = 1, 2, 3, 4, 5

# Every message of a request starts with where it stands: 🔵 the owner's turn, ⏳ on its way,
# ✅ ready or 🔴 a problem. A request that ended without a download has ❌.
READY = "✅ <b>In the library</b>"
LATER = ("🔔 Later", "remind")
DELETED = "❌ <b>Request deleted</b>"


def refusal(error):
    """What to show when Seerr doesn't do what the owner tapped."""
    if error.status in (401, 403):
        return ("🔴 <b>Seerr didn't allow it</b>\nIts API key can't manage requests.\n"
                "👉 Do it in Seerr itself.")
    return f"🔴 <b>That didn't work</b>\n{error}.\n👉 Try again."


class Requests:
    def __init__(self, seerr, sonarr, chat, store):
        self.seerr, self.sonarr, self.chat, self.store = seerr, sonarr, chat, store
        self.entries = store.data["requests"]

    def sync(self):
        """Tell the owner about new requests, and about ones decided in Seerr itself."""
        pending = self.list_requests("pending")
        approved = self.list_requests("processing")

        if not self.store.data["baseline"]:
            for request in approved:
                # setdefault: a title requested from Telegram may already be here.
                self.entries.setdefault(str(request["id"]), {"title": "", "state": "done"})
            self.store.data["baseline"] = True
            self.store.save()

        for request in reversed(pending):
            if str(request["id"]) not in self.entries:
                self.ask(self.add(request), request)
        for request in reversed(approved):
            if str(request["id"]) not in self.entries:
                key = self.add(request)
                self.offer_search(key, self.with_dates(key, "🔵 <b>Requested and approved</b>"))

        waiting = {str(r["id"]) for r in pending}
        for key, entry in list(self.entries.items()):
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
        self.entries[key] = {
            "title": title, "type": kind, "tmdb": tmdb, "poster": poster, "dates": dates,
            "state": "new",
        }
        if kind == "tv":
            self.entries[key].update(
                tvdb=request["media"].get("tvdbId"), seasons=seasons, ended=ended
            )
        return key

    def with_dates(self, key, text):
        return "\n".join(filter(None, [text, self.entries[key].get("dates")]))

    def ask(self, key, request):
        name = (request.get("requestedBy") or {}).get("displayName") or "Someone"
        self.entries[key]["who"] = html.escape(name)
        self.set_question(key)
        self.show_question(key)

    def set_question(self, key, news=""):
        """`news` is what a reminder has to say, and takes the place of the dates."""
        entry = self.entries[key]
        who = f" · {entry['who']}" if entry.get("who") else ""
        if news:
            entry["question"] = f"{news}\nApprove?{who}"
            return
        lines = [f"🔵 <b>Approve?</b>{who}"]
        if entry["type"] == "tv":
            lines.append(", ".join(map(season_name, entry["seasons"])) or "No season given")
        entry["question"] = self.with_dates(key, "\n".join(lines))

    def show_question(self, key, problem=""):
        text = self.entries[key]["question"] + (f"\n\n{problem}" if problem else "")
        self.chat.show(
            key, "pending", text, [("✅ Approve", "approve"), LATER, ("❌ Reject", "reject")]
        )

    def offer_search(self, key, text):
        if self.entries[key]["type"] == "tv":
            self.offer_seasons(key, text)
        else:
            self.chat.show(key, "approved", text, [("🔍 Find releases", "search"), LATER])

    def offer_seasons(self, key, text="", find=None):
        """Stays in the chat, as a season still airing is searched again for new episodes.

        `find` names what to look for in some seasons, in place of the season."""
        entry = self.entries[key]
        entry["lead"] = [text, find]  # to show the same again when an episode arrives
        overview = not text
        sent = entry.get("sent", {})
        filed, coming = [], []
        for season, parts in sent.items():
            done = entry.get("filed", {}).get(season, [])
            for mark, lines, some in (("✅", filed, [p for p in parts if p in done]),
                                      ("⬇️", coming, [p for p in parts if p not in done])):
                if some:
                    names = ", ".join(dict.fromkeys(some))
                    lines.append(f"{mark} {season_name(int(season))}: {names}")
        if not text:
            if coming:
                text = "⏳ <b>Downloading</b>"
            elif sent and len(sent) >= len(entry["seasons"]):
                text = READY
            else:
                text = "🔵 <b>Pick a season</b>"
                text = text if sent else self.with_dates(key, text)
        labels = {str(s): f"🔍 {season_name(s)}" for s in entry["seasons"]} | (find or {})
        buttons = [(labels[str(s)], "search", s) for s in entry["seasons"]]
        lines = [text, *(filed if overview else []), *coming]
        self.chat.show(key, "approved", "\n".join(lines), buttons + self.reminder_button(entry))

    def reminder_button(self, entry):
        if entry.get("follow"):
            return [("🔕 Stop reminders", "unfollow")]
        return [] if entry.get("ended") else [LATER]

    def show_wait(self, key, problem=""):
        entry = self.entries[key]
        wait = entry["wait"]
        # Saved without the icon by a version before it.
        text = wait["text"] if wait["text"].startswith("⏳") else f"⏳ {wait['text']}"
        text += f"\n\n{problem}" if problem else ""
        if not wait["approved"]:
            others = [("✅ Approve now", "approve"), ("❌ Reject", "reject")]
        elif entry["type"] == "tv":
            others = [("Back to the seasons", "leave")]
        else:
            others = [("🔍 Search now", "search"), ("🔕 Stop waiting", "leave")]
        self.chat.show(key, "waiting", text, [("📅 Change", "times"), *others])

    def go_back(self, key, problem=""):
        entry = self.entries[key]
        if entry.get("wait"):
            self.show_wait(key, problem)
        elif not self.approved(entry):
            self.show_question(key, problem)
        elif problem:
            self.offer_search(key, problem)
        else:
            self.show_left(key)

    def show_left(self, key):
        """After the owner leaves a title without picking a release."""
        if self.entries[key]["type"] == "tv":
            self.offer_seasons(key)
        else:
            self.offer_search(
                key, self.with_dates(key, "🔵 <b>Pick a release when you're ready</b>")
            )

    def approved(self, entry):
        """Whether Seerr's question is settled. A request can wait before or after that."""
        if entry["state"] == "waiting":
            return entry["wait"]["approved"]
        return entry["state"] != "pending"

    def status(self, key):
        """In Seerr. None if the request is gone."""
        try:
            return self.seerr.call("GET", f"/api/v1/request/{int(key)}")["status"]
        except ApiError as error:
            if error.status != 404:
                raise
            return None

    def decided_elsewhere(self, key):
        status = self.status(key)
        if status == APPROVED:
            self.offer_search(key, self.with_dates(key, "🔵 <b>Approved in Seerr</b>"))
        elif status != PENDING:
            self.show_ended(key, status)

    def show_ended(self, key, status):
        """For a request that Seerr won't pass on, or not any more."""
        if status == FAILED:
            self.show_failed(key)
            return
        texts = {None: "❌ <b>Deleted in Seerr</b>", DECLINED: "❌ <b>Rejected in Seerr</b>"}
        self.chat.show(key, "done", texts.get(status, READY))

    def show_failed(self, key):
        entry = self.entries[key]
        delete = ("🗑️ Delete request", "delete")
        if entry["type"] == "tv" and self.unknown_to_sonarr(entry):
            self.chat.show(
                key,
                "approved",
                "🔴 <b>Can't be downloaded</b>\nSonarr doesn't know this show.\n"
                "👉 Add it by hand in Sonarr, or delete the request.",
                [delete],
            )
            return
        service = "Sonarr" if entry["type"] == "tv" else "Radarr"
        self.chat.show(
            key,
            "approved",
            f"🔴 <b>Didn't reach {service}</b>\nSeerr couldn't add it.\n"
            f"👉 Retry. If it fails again, check that {service} is running.",
            [("🔄 Retry", "retry"), delete],
        )

    def unknown_to_sonarr(self, entry):
        """Only an empty answer proves it: Sonarr gives an error if its own source is down."""
        if not entry.get("tvdb"):
            return False
        query = {"term": f"tvdb:{int(entry['tvdb'])}"}
        try:
            return self.sonarr.call("GET", "/api/v3/series/lookup", query) == []
        except ApiError:
            return False

    def retry(self, key):
        """Have Seerr send a failed request again. False if it didn't; the owner has been told."""
        try:
            self.seerr.call("POST", f"/api/v1/request/{int(key)}/retry")
        except ApiError as error:
            if error.status == 404:
                self.show_ended(key, None)
                return False
            if error.status != 409:  # that is, unless somebody else has retried it already
                self.show_refusal(key, error)
                return False
        log(f"Request {key}: retry")
        return True

    def delete(self, key):
        try:
            deleted = self.delete_failed(key)
        except ApiError as error:
            self.show_refusal(key, error)
            return
        if not deleted:
            self.decided_elsewhere(key)

    def delete_failed(self, key):
        """Only the request in Seerr: titles and files stay. False if it isn't a failed one."""
        status = self.status(key)
        if status not in (FAILED, None):
            return False
        if status:
            try:
                self.seerr.call("DELETE", f"/api/v1/request/{int(key)}")
            except ApiError as error:
                if error.status != 404:
                    raise
            log(f"Request {key}: deleted")
        if self.entries.get(key, {}).get("state", "done") != "done":
            self.chat.show(key, "done", DELETED)
        return True

    def show_refusal(self, key, error):
        """With the same buttons, to try again."""
        entry = self.entries[key]
        buttons = [(b["text"], b["callback_data"].split(":")[0]) for [b] in entry["buttons"]]
        self.chat.show(key, entry["state"], refusal(error), buttons)

    def decide(self, key, decision):
        try:
            self.seerr.call("POST", f"/api/v1/request/{key}/{decision}")
            log(f"Request {key}: {decision}")
            return True
        except ApiError as error:
            if error.status in (404, 409):
                self.decided_elsewhere(key)
            else:
                self.go_back(key, refusal(error))
            return False

    def reject(self, key):
        if self.decide(key, "decline"):
            self.chat.show(key, "done", "❌ <b>Rejected</b>")
