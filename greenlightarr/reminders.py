"""Reminders for titles that aren't out yet, and for new episodes."""

import time
from datetime import timedelta

from . import clock
from .api import ApiError, log
from .chat import short
from .clock import in_days, today
from .dates import (
    AFTER_EPISODE, day_name, episode_list, episode_names, film_dates, film_days, has_ended,
    next_dates, read_date, season_name, show_dates,
)
from .downloads import LIST_LIFE

# In days.
AFTER_DIGITAL = 7  # the date is the first in any country, and good releases take a few days
AFTER_CINEMAS = 60  # when to ask about a film that still has no digital date
ASK_AGAIN = 30
LATER = [("3 days", 3), ("1 week", 7), ("1 month", 30)]

REMIND_HOUR = 9  # no reminders at night


class Reminders:
    def __init__(self, seerr, chat, requests, downloads, store):
        self.seerr, self.chat, self.store = seerr, chat, store
        self.requests, self.downloads = requests, downloads
        self.entries = store.data["requests"]
        self.retry = {}  # request id -> when to check its dates again after an error

    def remind(self, key, delay=AFTER_DIGITAL):
        """Wait for the title's dates, or let the owner say when if they are of no more help."""
        entry = self.entries[key]
        wait = {"approved": self.requests.approved(entry), "delay": delay}
        # What aired before this is out already.
        follow = {"told": in_days(-AFTER_EPISODE).isoformat()} if entry["type"] == "tv" else None
        try:
            step, text = self.plan(key, wait, follow)
        except ApiError as error:
            self.requests.go_back(
                key, f"🔴 <b>The dates couldn't be checked</b>\n{error}.\n👉 Try again."
            )
            return
        if step != "wait":
            self.offer_times(key)
            return
        self.downloads.found.pop(key, None)
        if follow:
            entry["follow"] = follow
            if wait["approved"]:
                self.requests.offer_seasons(key, text)
                return
        entry["wait"] = wait
        self.requests.show_wait(key)

    def plan(self, key, wait, follow):
        """What to do today, and the text for it: "wait", "remind", "ask" or "over".

        Asks Seerr for the dates, which come from TMDB, and Sonarr for the files. Neither costs
        a search."""
        entry = self.entries[key]
        details = self.seerr.call("GET", f"/api/v1/{entry['type']}/{int(entry['tmdb'])}")
        # A first date, or a later one, may have come up since the request.
        entry["dates"] = show_dates(details, entry["seasons"]) if follow else film_dates(details)
        if follow:
            step, text, note = self.plan_show(key, details, wait, follow)
            follow["note"] = note
        else:
            step, text, note = self.plan_film(details, wait)
        wait.update(text=text, note=note)
        return step, text

    def plan_film(self, details, wait):
        digital, cinemas = film_days(details)
        dates = film_dates(details)
        wait["digital"] = digital.isoformat() if digital else None
        if digital:
            due = digital + timedelta(days=wait["delay"])
            if due <= today():
                return "remind", f"🔵 <b>Out on digital</b>\n{dates}", ""
            title = "Not out yet" if digital > today() else "Just out"
            text = f"⏳ <b>{title}</b>\n{dates}\n🔔 Reminder: {day_name(due)}"
            return "wait", text, day_name(due)
        return self.plan_question(wait, "digital date", dates, cinemas)

    def plan_show(self, key, details, wait, follow):
        """Remind only of aired episodes that aren't on disk."""
        entry = self.entries[key]
        episodes, unknown = self.episodes(entry, details)
        only_season = len(entry["seasons"]) == 1
        told, out = read_date(follow["told"]), in_days(-AFTER_EPISODE)
        aired = [e for e in episodes if told < e[0] <= out]
        coming = [e for e in episodes if e[0] > out]
        latest = max((e[0] for e in episodes), default=None)
        # TMDB may list the next episode late, so a season isn't over as soon as its list is.
        fresh = "note" in follow and latest and latest > in_days(-ASK_AGAIN)
        have = {s: self.downloads.on_file(key, s) for s in {e[1] for e in aired}}
        # Only from here on, as Sonarr may not have answered and this is tried again.
        missing = [e for e in aired if e[2] not in have[e[1]]]
        follow["over"] = not coming and (has_ended(details) or not (unknown or fresh))
        follow["dates"] = None
        if aired:
            follow["told"] = out.isoformat()
        if missing:
            some = "episodes" if len(missing) > 1 else "episode"
            lines = [f"🔵 <b>New {some}: {short(episode_names(missing, only_season), 200)}</b>"]
            find = {}
            for season in sorted({e[1] for e in missing}):
                where = "" if only_season else f"{season_name(season)}: "
                if have[season]:
                    lines.append(f"✅ {where}{short(episode_list(have[season]), 100)}")
                names = episode_list([e[2] for e in missing if e[1] == season])
                find[str(season)] = f"🔍 Find {where}{short(names, 25)}"
            follow["find"] = find
            return "remind", "\n".join(lines), "no date yet"
        if coming:
            first = min(coming)[0]
            names = episode_names([e for e in coming if e[0] == first], only_season)
            follow["dates"] = next_dates(names, first)
            text = f"⏳ <b>Waiting for the next episode</b>\n{follow['dates']}"
            return "wait", text, f"{names}, {day_name(first + timedelta(days=AFTER_EPISODE))}"
        if follow["over"]:
            return "over", "🔵 <b>Every episode has aired</b>", ""
        if wait["approved"]:
            text = "⏳ <b>Waiting for new episodes</b>\n📅 No dates yet. I check every day."
            return "wait", text, "no date yet"
        return self.plan_question(wait, "date for new episodes", "📅 No dates yet")

    def plan_question(self, wait, missing, dates, cinemas=None):
        """Without a date, ask from time to time, as TMDB may never get one."""
        days = [read_date(wait.get("ask")), cinemas and cinemas + timedelta(days=AFTER_CINEMAS)]
        ask = max(filter(None, days), default=None)
        if not wait.get("ask") and (not ask or ask <= today()):
            ask = in_days(ASK_AGAIN)
        wait["ask"] = ask.isoformat()
        if ask <= today():
            return "ask", f"🔵 <b>Still no {missing}</b>\n{dates}", ""
        text = (f"⏳ <b>Not out yet</b>\n{dates}\n"
                f"🔔 Reminder: {day_name(ask)}, or sooner if a date comes up")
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

    def offer_times(self, key):
        entry = self.entries[key]
        digital = read_date((entry.get("wait") or {}).get("digital"))
        delays = [("On release day", 0), ("3 days after", 3), ("1 week after", 7)]
        buttons = [
            (label, "delay", days) for label, days in delays
            if digital and digital + timedelta(days=days) > today()
        ]
        text = self.requests.with_dates(key, "🔵 <b>When do I remind you?</b>")
        buttons = buttons or [(label, "snooze", days) for label, days in LATER]
        state = entry["state"] if entry["state"] in ("pending", "waiting") else "approved"
        self.chat.show(key, state, text, [*buttons, ("Back", "back")])

    def back(self, key):
        """To the list of releases if there was one, as another search would cost."""
        if self.picking(key):
            self.downloads.choose(key, 0)
        else:
            self.requests.go_back(key)

    def picking(self, key):
        """Whether a list of releases is still good."""
        return key in self.downloads.found and (
            time.monotonic() < self.downloads.listed[key] + LIST_LIFE
        )

    def snooze(self, key, days):
        entry = self.entries[key]
        self.downloads.found.pop(key, None)
        day = in_days(days)
        entry["wait"] = {
            "approved": self.requests.approved(entry), "snooze": day.isoformat(),
            "text": self.requests.with_dates(key, "⏳ <b>Waiting</b>")
            + f"\n🔔 Reminder: {day_name(day)}", "note": day_name(day),
        }
        entry.pop("follow", None)  # the owner's own date replaces the episodes'
        self.requests.show_wait(key)

    def unfollow(self, key):
        self.entries[key].pop("follow", None)
        self.requests.offer_seasons(key)

    def waiting_list(self):
        lines = []
        for entry in self.entries.values():
            note = (entry.get("wait") or entry.get("follow") or {}).get("note")
            if note:
                lines.append(f"• {short(entry['title'], 80)}: {note}")
        more = [f"…and {len(lines) - 20} more"] if len(lines) > 20 else []
        return ["", "🔔 Waiting for later", *lines[:20], *more] if lines else []

    def check(self):
        """Once a day for each title that waits."""
        if clock.now().hour < REMIND_HOUR:
            return
        for key, entry in list(self.entries.items()):
            if not (entry.get("wait") or entry.get("follow")):
                continue
            if entry.get("checked") == today().isoformat():
                continue
            if time.monotonic() < self.retry.get(key, 0):
                continue
            if self.picking(key):
                continue
            try:
                self.check_one(key)
            except ApiError as error:
                log(f"Request {key}: dates not checked, will retry ({error})")
                self.retry[key] = time.monotonic() + 3600
                continue
            entry["checked"] = today().isoformat()
            self.store.save()

    def check_one(self, key):
        entry = self.entries[key]
        waiting, follow = entry.get("wait"), entry.get("follow")
        if waiting and waiting.get("snooze"):
            if read_date(waiting["snooze"]) <= today():
                text = "🔵 <b>You asked for a reminder</b>"
                self.send_reminder(key, self.requests.with_dates(key, text))
            return
        before = waiting and waiting["text"]
        wait = waiting or {"approved": self.requests.approved(entry)}
        dates = (follow or {}).get("dates")
        step, text = self.plan(key, wait, follow)
        find = (follow or {}).pop("find", None)
        if follow and follow["over"]:
            entry.pop("follow")
        if step == "remind" or waiting and step in ("ask", "over"):
            self.send_reminder(key, text, find)
        elif waiting and text != before:
            self.requests.show_wait(key)
        elif dates and dates != follow["dates"] and dates in entry["text"]:
            # Got without a reminder, so the dates on screen are the old ones.
            self.requests.offer_seasons(key, text if step == "wait" else "")

    def send_reminder(self, key, text, find=None):
        """A new message, as Telegram doesn't notify about edited ones."""
        entry = self.entries[key]
        approved = self.requests.approved(entry)
        self.downloads.found.pop(key, None)
        if entry.get("message_id"):
            try:
                self.chat.remove_buttons(entry["message_id"])
            except ApiError as error:
                log(f"Request {key}: old buttons not removed ({error})")  # they do nothing anyway
        entry.update(message_id=None, photo=False)
        log(f"Request {key}: reminder")
        if approved:
            if find:
                self.requests.offer_seasons(key, text, find)
            else:
                self.requests.offer_search(key, text)
            return
        self.requests.set_question(key, text)
        self.requests.show_question(key)
