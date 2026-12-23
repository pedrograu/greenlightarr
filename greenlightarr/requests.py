"""Requests in Seerr: new ones, the decision on each, and the question it leaves on screen."""

import html

from .api import ApiError, log
from .dates import film_dates, has_ended, season_name, show_dates

PENDING, APPROVED, DECLINED, FAILED, COMPLETED = 1, 2, 3, 4, 5


class Requests:
    def __init__(self, seerr, chat, store):
        self.seerr, self.chat, self.store = seerr, chat, store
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
                self.offer_search(key, self.with_dates(key, "✅ Requested and already approved."))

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
        return "\n".join(filter(None, [text, self.entries[key]["dates"]]))

    def ask(self, key, request):
        who = html.escape((request.get("requestedBy") or {}).get("displayName") or "Someone")
        text = f"⏳ Requested by {who}."
        if request["type"] == "tv":
            names = ", ".join(map(season_name, self.entries[key]["seasons"]))
            text = f"⏳ Show requested by {who}: {names or 'no season given'}."
        self.entries[key].update(question=self.with_dates(key, text), who=who)
        self.show_question(key)

    def show_question(self, key, problem=""):
        entry = self.entries[key]
        text = entry["question"] + (f"\n\n{problem}" if problem else "")
        self.chat.show(key, "pending", text, [
            ("✅ Approve", "approve"),
            (entry.get("later") or "🔔 Remind me", "remind"),
            ("❌ Reject", "reject"),
        ])

    def offer_search(self, key, text, label="🔍 Find releases"):
        if self.entries[key]["type"] == "tv":
            self.offer_seasons(key, text)
            return
        self.chat.show(key, "approved", text, [
            (label, "search"), ("🔔 Remind me later", "remind"), ("Not now", "leave"),
        ])

    def offer_seasons(self, key, text):
        """Stays in the chat, as a season still airing is searched again for new episodes."""
        entry = self.entries[key]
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
        self.chat.show(key, "approved", text, buttons)

    def show_wait(self, key, problem=""):
        entry = self.entries[key]
        wait = entry["wait"]
        text = f"🔔 {wait['text']}" + (f"\n\n{problem}" if problem else "")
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
            self.offer_search(key, "")
            return
        self.chat.show(
            key,
            "approved",
            "Nothing downloaded. The film stays in Radarr, approved.",
            [("🔍 Search again", "search"), ("🔔 Remind me later", "remind")],
        )

    def approved(self, entry):
        """Whether Seerr's question is settled. A request can wait before or after that."""
        if entry["state"] == "waiting":
            return entry["wait"]["approved"]
        return entry["state"] != "pending"

    def decided_elsewhere(self, key):
        try:
            status = self.seerr.call("GET", f"/api/v1/request/{key}")["status"]
        except ApiError as error:
            if error.status != 404:
                raise
            self.chat.show(key, "done", "❌ Deleted in Seerr.")
            return
        if status == DECLINED:
            self.chat.show(key, "done", "❌ Rejected in Seerr.")
        elif status == COMPLETED:
            self.chat.show(key, "done", "✅ Already in the library.")
        elif status == FAILED:
            self.chat.show(
                key, "done", "⚠️ Approved, but Seerr couldn't pass it on. Open Seerr to retry."
            )
        elif status == APPROVED:
            self.offer_search(key, "✅ Approved in Seerr.")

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

    def reject(self, key):
        if self.decide(key, "decline"):
            self.chat.show(key, "done", "❌ Rejected.")
