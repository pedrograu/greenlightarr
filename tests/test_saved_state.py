"""What the version of commit 83bc4de left in state.json, with its texts and buttons."""

import json

from .common import BotCase, SEARCH
from .fakes import season_release

DATES = "📅 On digital since 1 January 2026"
TITLE = "<b>Dune: Part Two (2024)</b>"
FOLLOW = {"told": "2027-02-27", "over": False, "note": "Season 2 E01, 7 March"}
NEXT = "I'll remind you 2 days after each episode airs. Next: Season 2 E01, on 7 March."


def film(state, text, *buttons, **more):
    return {
        "title": "Dune: Part Two (2024)", "type": "movie", "tmdb": 693134, "poster": "/dune.jpg",
        "dates": DATES, "question": f"⏳ Requested by Ana.\n{DATES}", "who": "Ana",
        "state": state, "text": f"{TITLE}\n{text}", "buttons": buttons, **more,
    }


def show(state, text, *buttons, **more):
    return {
        "title": "ER (1994)", "type": "tv", "tmdb": 4588, "poster": None, "tvdb": 70761,
        "seasons": [2], "ended": False, "dates": "📅 Season 2: no air date known",
        "question": "⏳ Show requested by Ana: Season 2.\n📅 Season 2: no air date known",
        "who": "Ana", "state": state, "text": f"<b>ER (1994)</b>\n{text}", "buttons": buttons, **more,
    }


class SavedStateTest(BotCase):
    def check_icons(self):
        del self.world.messages[1]  # an old one, which a reminder may leave as it was
        super().check_icons()

    def load(self, entry, status=2):
        """Start the bot with one saved request, whose message is in the chat."""
        self.set_clock("2027-03-01")
        self.film_released(("US", 4, "2026-01-01"))
        self.world.titles[("tv", 4588)].update(
            status="Returning Series", lastEpisodeToAir={"seasonNumber": 2},
            seasons=[{"seasonNumber": 2}])
        self.world.air_days = {2: ["2027-03-05", "2027-03-12"]}
        self.world.request(1, kind=entry["type"], tmdb=entry["tmdb"], status=status, seasons=(2,))
        buttons = [[{"text": label, "callback_data": ":".join([action, "1", "0ld", *extra])}]
                   for label, action, *extra in entry["buttons"]]
        entry = {**entry, "buttons": buttons, "nonce": "0ld", "undelivered": False,
                 "message_id": 1, "photo": bool(entry["poster"])}
        message = {"text": entry["text"], "reply_markup": {"inline_keyboard": buttons}}
        self.world.messages = {1: {**message, "photo": "x"} if entry["photo"] else message}
        with open(self.state, "w") as file:
            json.dump({"offset": 0, "baseline": True, "requests": {"1": entry}}, file)
        self.bot = self.start()
        self.bot.check_seerr()

    def test_waiting_for_approval(self):
        self.load(film("pending", f"⏳ Requested by Ana.\n{DATES}", ("✅ Approve", "approve"),
                       ("🔔 Remind me", "remind"), ("❌ Reject", "reject")), status=1)
        self.tap("Remind me")
        self.tap("Back")
        self.assertIn("🔵 <b>Approve?</b> · Ana", self.last()["text"])
        self.tap("Approve")
        self.assertIn("Pick a release", self.last()["text"])
        self.assertEqual(1, len(self.world.messages))

    def test_waiting_for_a_date(self):
        text = "On digital from 16 March 2027. I'll remind you on 23 March."
        wait = {"approved": False, "delay": 7, "digital": "2027-03-16", "text": text,
                "note": "23 March"}
        self.load(film("waiting", f"🔔 {text}", ("📅 Change", "times"),
                       ("✅ Approve now", "approve"), ("❌ Reject", "reject"), wait=wait), status=1)
        self.film_released(("US", 4, "2027-03-16"))
        self.tap("Change")
        self.tap("Back")
        self.assertIn("⏳ On digital from 16 March", self.last()["text"])
        self.assertEqual(1, self.on("2027-03-02"))
        self.assertIn("⏳ <b>Not out yet</b>\n📅 On digital: 16 March 2027", self.last()["text"])
        self.assertEqual(2, self.on("2027-03-23"))

    def test_waiting_for_a_chosen_day(self):
        wait = {"approved": True, "snooze": "2027-03-08", "text": "I'll remind you on 8 March.",
                "note": "8 March"}
        self.load(film("waiting", "🔔 I'll remind you on 8 March.", ("📅 Change", "times"),
                       ("🔍 Search now", "search"), ("🔕 Stop waiting", "leave"), wait=wait))
        self.assertEqual(2, self.on("2027-03-08"))
        self.assertEqual(["🔍 Find releases", "🔔 Later"], self.buttons())

    def test_download_gets_a_way_out(self):
        self.world.movies[693134] = {"id": 7, "hasFile": False}
        self.load(film("downloading", "⬇️ Downloading, 12.4 GB.\n<i>Dune.Part.Two</i>"))
        self.assertIn("⏳ <b>Downloading</b> · 12.4 GB", self.last()["text"])
        self.world.queue = [{"id": 1}]
        self.tap("Pick another")
        self.assertIn("Still in Radarr's queue", self.last()["text"])
        self.world.movies[693134]["hasFile"] = True
        self.bot.downloads.check()
        self.assertIn("In the library", self.last()["text"])
        self.assertEqual(1, len(self.world.messages))

    def test_list_of_releases(self):
        self.world.movies[693134] = {"id": 7, "hasFile": False}
        self.load(film("choosing", "Pick a release:", ("⭐ 1 · WEBDL-1080p · 9.0 GB", "get", "0"),
                       ("Show more (2)", "more", "5"), ("None of these", "leave")))
        self.tap("⭐ 1")
        self.assertIn("That list is too old", self.last()["text"])
        self.assertEqual([], self.world.grabbed)
        self.tap("Search again")
        self.assertEqual(1, self.world.count(*SEARCH))

    def test_film_that_had_not_reached_radarr(self):
        self.load(film("approved", "⚠️ Approved, but it hasn't reached Radarr.",
                       ("🔄 Try again", "search"), ("🔔 Remind me later", "remind"),
                       ("Not now", "leave")), status=4)
        self.tap("Try again")
        self.assertEqual(["🔄 Retry", "🗑️ Delete request"], self.buttons())

    def test_show_with_reminders(self):
        self.world.add_series()
        self.load(show("approved", f"🔔 {NEXT}\n⬇️ Season 2: E01", ("🔍 Season 2", "search", "2"),
                       ("🔕 Stop reminders", "unfollow"), sent={"2": ["E01"]}, follow=FOLLOW))
        self.world.episodes_filed = {1}
        self.assertEqual(1, self.on("2027-03-07"))
        self.assertIn("✅ <b>In the library</b>\n✅ Season 2: E01", self.last()["text"])
        self.assertEqual(2, self.on("2027-03-14"))
        self.assertIn("🔵 <b>New episode: E02</b>\n✅ E01", self.last()["text"])
        self.world.season_releases = [season_release(2, [2], season=2)]
        self.tap("Find E02")
        self.assertIn("⭐ 1 · E02", self.buttons()[0])

    def test_show_waiting_for_approval_and_an_episode(self):
        self.load(show("waiting", f"🔔 {NEXT}", ("📅 Change", "times"), ("✅ Approve now", "approve"),
                       ("❌ Reject", "reject"), follow=FOLLOW,
                       wait={"approved": False, "delay": 7, "text": NEXT, "note": FOLLOW["note"]}),
                  status=1)
        self.assertEqual(2, self.on("2027-03-07"))
        self.assertIn("🔵 <b>New episode: E01</b>\nApprove? · Ana", self.last()["text"])
        self.world.add_series()
        self.tap("Approve")
        self.assertEqual([2], self.world.season_searches)

    def test_show_already_downloading(self):
        self.world.add_series()
        self.world.season_queue = [{"seasonNumber": 2}]
        self.load(show("approved", "⬇️ Season 2: 1 episode already downloading in Sonarr.",
                       ("🔍 Search anyway", "search", "2", "anyway"), ("Back", "leave")))
        self.tap("Search anyway")
        self.assertEqual([2], self.world.season_searches)
