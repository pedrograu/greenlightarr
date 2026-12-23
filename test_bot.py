import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta

import bot as bot_module
from bot import Api, ApiError, Bot, Store
from fakes import OWNER, RADARR_KEY, SEERR_KEY, SONARR_KEY, TOKEN, World, release, season_release

SEARCH = ("GET", "/api/v3/release")
GRAB = ("POST", "/api/v3/release")


class BotTest(unittest.TestCase):
    def setUp(self):
        self.world = World()
        self.addCleanup(self.world.close)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = os.path.join(folder.name, "state.json")
        self.logs = io.StringIO()
        redirect = contextlib.redirect_stderr(self.logs)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)
        self.bot = self.start()

    def start(self):
        url = self.world.url
        bot = Bot(
            Api("Telegram", f"{url}/bot{TOKEN}"),
            Api("Seerr", url, {"X-Api-Key": SEERR_KEY}),
            Api("Radarr", url, {"X-Api-Key": RADARR_KEY}),
            Api("Sonarr", url, {"X-Api-Key": SONARR_KEY}),
            OWNER, Store(self.state), sleep=lambda _: None,
        )
        bot.recover()
        return bot

    def tap(self, label, **kwargs):
        data = self.world.tap(label, **kwargs)
        self.bot.step(0)
        return data

    def last(self):
        return self.world.messages[max(self.world.messages)]

    def buttons(self):
        return [b["text"] for row in self.last()["reply_markup"]["inline_keyboard"] for b in row]

    def send(self, text, sender=OWNER):
        self.world.add_update({"message": {"from": {"id": sender}, "chat": {"id": sender},
                                           "text": text}})
        self.bot.step(0)

    def search(self, title):
        self.send("🔍 Search")
        self.send(title)

    def request_and_approve(self):
        self.world.request(1)
        self.bot.check_seerr()
        self.tap("Approve")

    def test_film_from_request_to_download(self):
        self.world.request(1)
        self.bot.check_seerr()
        self.assertIn("Dune: Part Two (2024)", self.last()["text"])
        self.assertIn("Ana", self.last()["text"])
        self.assertEqual(0, self.world.count(*SEARCH))

        self.tap("Approve")
        self.assertEqual(2, self.world.seerr[1]["status"])
        self.assertEqual(1, self.world.count(*SEARCH))
        self.assertIn("WEBDL-1080p · Spanish, English · 9.0 GB · 11 seeders", self.last()["text"])
        self.assertIn("⭐ <b>1.</b>", self.last()["text"])
        self.assertIn("&lt;x&gt;", self.last()["text"])
        self.assertEqual([], self.world.grabbed)

        self.tap("2 ·")
        self.assertEqual([{"guid": "guid-2", "indexerId": 1}], self.world.grabbed)
        self.assertIn("Downloading", self.last()["text"])
        self.assertEqual([], self.buttons())
        self.assertEqual(1, len(self.world.messages))

    def test_film_found_by_title_then_requested(self):
        self.search("dune")
        self.assertEqual(["dune"], self.world.searched)
        text = self.last()["text"]
        self.assertIn("➕ 🎬 <b>Dune: Part Two (2024)</b>\n", text)
        self.assertIn("✅ 🎬 <b>Dune (1984)</b> · In the library", text)
        self.assertNotIn("Someone Famous", text)
        self.assertIn("<b>Dunes &amp; &lt;Sand&gt;</b>\n", text)
        self.assertIn("🟡 📺 <b>ER (1994)</b> · Partly in the library", text)
        self.assertEqual(
            ["➕ Dune: Part Two (2024)", "➕ Dunes & <Sand>", "➕ ER (1994)"], self.buttons()
        )
        self.assertEqual({}, self.world.seerr)

        self.tap("Dune: Part Two")
        request = self.world.seerr[1]
        self.assertEqual(("movie", 693134), (request["type"], request["media"]["tmdbId"]))
        self.assertEqual(2, len(self.world.messages))  # the question, then the list it became
        self.assertIn("<b>Dune: Part Two (2024)</b>\n✅ Requested.", self.last()["text"])
        self.assertEqual(0, self.world.count(*SEARCH))

        self.bot.check_seerr()
        self.assertEqual(2, len(self.world.messages))
        self.tap("Find releases")
        self.assertEqual(1, self.world.count(*SEARCH))
        self.assertIn("Pick a release", self.last()["text"])

    def test_search_button_asks_for_a_title(self):
        self.send("/start")
        keyboard = self.last()["reply_markup"]["keyboard"]
        self.assertEqual([["🔍 Search", "ℹ️ Status"]], [[b["text"] for b in row] for row in keyboard])
        self.send("🔍 Search")
        self.assertIn("Which title?", self.last()["text"])
        markup = self.last()["reply_markup"]
        self.assertEqual(keyboard, markup["keyboard"])
        self.assertEqual("Title of a film or show", markup["input_field_placeholder"])
        self.send("  ER ")
        self.assertEqual(["ER"], self.world.searched)
        self.tap("ER (1994)")
        self.assertEqual("tv", self.world.seerr[1]["type"])
        self.assertEqual(["🔍 Season 1", "🔍 Season 2"], self.buttons())
        self.assertEqual(0, self.world.count("GET", "/api/v3/release"))

    def test_title_that_needs_approval(self):
        self.world.new_request_status = 1
        self.search("dune")
        self.tap("Dune: Part Two")
        self.assertEqual(["✅ Approve", "🔔 Remind me", "❌ Reject"], self.buttons())
        self.tap("Approve")
        self.assertEqual(2, self.world.seerr[1]["status"])

    def test_title_already_requested(self):
        self.world.request(5)
        self.search("dune")
        self.tap("Dune: Part Two")
        self.assertIn("already requested", self.last()["text"])
        self.assertEqual([], self.buttons())
        self.assertEqual([5], list(self.world.seerr))

    def test_only_the_latest_list_of_titles_works(self):
        self.search("dune")
        self.search("dune")
        first, second = (self.world.messages[n]["reply_markup"]["inline_keyboard"][0][0]
                         ["callback_data"] for n in (2, 4))
        self.world.send_data(first)
        self.bot.step(0)
        self.assertEqual({}, self.world.seerr)
        self.world.send_data(second)
        self.world.send_data(second)
        self.bot.step(0)
        self.assertEqual([1], list(self.world.seerr))

    def test_nothing_found_or_seerr_down(self):
        self.world.search_results = [{"id": 1, "mediaType": "person", "name": "Someone"}]
        self.search("nobody")
        self.assertEqual("Nothing in Seerr matches “nobody”.", self.last()["text"])
        self.world.fail[("GET", "/api/v1/search")] = (500, {})
        self.search("dune")
        self.assertIn("didn't work (Seerr: error 500)", self.last()["text"])

    def test_title_is_sent_safely(self):
        self.search("Amélie & co + 100% x?y")
        self.assertEqual(["Amélie & co + 100% x?y"], self.world.searched)

    def test_text_is_searched_only_after_the_search_button(self):
        for text in ("/start", "ℹ️ Status", "/search Dune"):
            self.send(text)
            self.assertIn("I'm running", self.last()["text"])
        self.send("dune")
        self.assertEqual("Tap 🔍 Search to look up a title.", self.last()["text"])
        self.assertIn("keyboard", self.last()["reply_markup"])

        self.send("🔍 Search")
        self.send("ℹ️ Status")
        self.send("dune")
        self.assertEqual([], self.world.searched)

        self.search("dune")
        self.send("dune")
        self.assertEqual(["dune"], self.world.searched)

    def announce(self, number, **request):
        self.world.request(number, **request)
        self.bot.check_seerr()
        return self.last()["text"]

    def film_released(self, *releases):
        """Each release is (country, type, day)."""
        self.world.titles[("movie", 693134)]["releases"] = {"results": [
            {"iso_3166_1": country,
             "release_dates": [{"type": kind, "release_date": f"{day}T00:00:00.000Z"}]}
            for country, kind, day in releases
        ]}

    def test_first_digital_date_of_a_film(self):
        self.film_released(("ES", 4, "2024-05-21"), ("US", 3, "2024-03-01"),
                           ("US", 4, "2024-04-16"), ("FR", 5, "2024-04-01"))
        text = self.announce(1)
        self.assertIn("Requested by Ana.\n📅 On digital since 16 April 2024", text)
        self.assertEqual(["✅ Approve", "🔔 Remind me", "❌ Reject"], self.buttons())

        self.film_released(("US", 4, "2999-01-20"))
        self.assertIn("\n🔜 <b>Not out yet: on digital from 20 January 2999</b>", self.announce(2))

    def test_film_without_a_digital_date(self):
        self.film_released(("FR", 1, "2024-02-06"), ("US", 3, "2024-03-01"), ("ES", 2, "2024-02-29"))
        self.assertIn("📅 No digital date known · in cinemas since 29 February 2024", self.announce(1))
        self.film_released(("US", 4, ""))
        self.assertTrue(self.announce(2).endswith("📅 No digital date known"))

    def test_dates_of_the_requested_seasons(self):
        self.world.titles[("tv", 4588)]["seasons"] = [
            {"seasonNumber": 0, "airDate": "1990-01-01"},
            {"seasonNumber": 1, "airDate": "1994-09-19"},
            {"seasonNumber": 2, "airDate": "1995-09-21"},
            {"seasonNumber": 3, "airDate": "2999-09-26"},
            {"seasonNumber": 4, "airDate": None},
        ]
        text = self.announce(1, kind="tv", tmdb=4588, seasons=(0, 1, 2, 3))
        self.assertTrue(text.endswith("\n📅 Season 1: on air since 19 September 1994"
                                      "\n📅 Season 3: on air from 26 September 2999"))
        text = self.announce(2, kind="tv", tmdb=4588, seasons=(4,))
        self.assertTrue(text.endswith("\n📅 Season 4: no air date known"))

    def test_dates_when_already_approved(self):
        self.film_released(("US", 4, "2024-04-16"))
        self.bot.check_seerr()
        text = self.announce(1, status=2)
        self.assertIn("already approved.\n📅 On digital since 16 April 2024", text)

    def test_no_dates_when_seerr_gives_no_details(self):
        self.world.fail[("GET", "/api/v1/movie/693134")] = (500, {})
        text = self.announce(1)
        self.assertIn("Requested by Ana.", text)
        self.assertNotIn("📅", text)

    def set_clock(self, day, hour=12):
        moment = datetime.fromisoformat(day) + timedelta(hours=hour)
        self.addCleanup(setattr, bot_module, "now", bot_module.now)
        bot_module.now = lambda: moment

    def on(self, day, hour=12):
        """What the bot does that day without being asked."""
        self.set_clock(day, hour)
        self.bot.check_seerr()
        self.bot.check_downloads()
        self.bot.check_reminders()
        return len(self.world.messages)

    def test_film_waits_for_its_digital_date(self):
        self.set_clock("2026-12-23")
        self.film_released(("US", 3, "2026-12-16"))
        self.announce(1)
        self.tap("Remind me")
        self.assertIn("I'll ask you on 14 February 2027 if", self.last()["text"])
        self.assertEqual(["📅 Change", "✅ Approve now", "❌ Reject"], self.buttons())
        self.assertEqual(1, self.on("2027-02-13"))

        self.assertEqual(2, self.on("2027-02-14"))
        self.assertIn("🔔 Still no digital date. Keep waiting?\n⏳ Requested by Ana.", self.last()["text"])
        self.assertEqual([], self.world.messages[1]["reply_markup"]["inline_keyboard"])
        self.assertEqual(2, self.on("2027-02-15"))
        self.tap("Keep waiting")
        self.assertIn("ask you on 17 March", self.last()["text"])

        self.film_released(("US", 4, "2027-03-16"))
        self.assertEqual(2, self.on("2027-03-02"))
        self.assertIn("On digital from 16 March 2027. I'll remind you on 23 March.", self.last()["text"])
        self.assertEqual(2, self.on("2027-03-22"))
        self.assertEqual(2, self.on("2027-03-23", hour=8))
        self.assertEqual(3, self.on("2027-03-23", hour=9))
        self.assertIn("🔔 Out on digital since 16 March 2027.", self.last()["text"])
        self.assertIn("photo", self.last())
        self.assertEqual(3, self.on("2027-03-24"))
        self.assertEqual(1, self.world.seerr[1]["status"])
        self.assertEqual(0, self.world.count(*SEARCH))
        self.tap("Approve")
        self.assertEqual(1, self.world.count(*SEARCH))
        self.assertIn("Pick a release", self.last()["text"])

    def test_change_when_to_be_reminded(self):
        self.set_clock("2027-03-01")
        self.film_released(("US", 4, "2027-03-16"))
        self.announce(1)
        self.tap("Remind me")
        self.tap("Change")
        self.assertEqual(["On release day", "3 days after", "1 week after", "Back"], self.buttons())
        self.tap("Back")
        self.assertIn("on 23 March", self.last()["text"])
        self.tap("Change")
        self.tap("On release day")
        self.assertIn("remind you on 16 March", self.last()["text"])
        self.assertEqual(2, self.on("2027-03-16"))

    def test_film_already_out_waits_for_a_chosen_time(self):
        self.set_clock("2027-03-01")
        self.film_released(("US", 4, "2026-01-01"))
        self.announce(1)
        self.tap("Remind me")
        self.assertEqual(["3 days", "1 week", "1 month", "Back"], self.buttons())
        self.tap("Back")
        self.assertIn("Requested by Ana", self.last()["text"])
        self.tap("Remind me")
        self.tap("1 week")
        self.assertIn("remind you on 8 March", self.last()["text"])
        self.assertEqual(1, self.on("2027-03-07"))
        self.bot = self.start()
        self.assertEqual(2, self.on("2027-03-08"))
        self.assertIn("You asked me to remind you", self.last()["text"])

    def test_approved_film_without_a_good_release(self):
        self.set_clock("2027-03-01")
        self.film_released(("US", 4, "2026-01-01"))
        self.request_and_approve()
        self.tap("Remind me later")
        self.tap("3 days")
        self.assertEqual(["📅 Change", "🔍 Search now", "🔕 Stop waiting"], self.buttons())
        self.assertEqual(2, self.on("2027-03-04"))
        self.assertEqual(1, self.world.count(*SEARCH))
        self.tap("Find releases")
        self.assertEqual(2, self.world.count(*SEARCH))

    def test_decision_in_seerr_ends_the_wait(self):
        self.set_clock("2027-03-01")
        self.announce(1)
        self.tap("Remind me")
        self.world.seerr[1]["status"] = 3
        self.on("2027-03-02")
        self.assertIn("Rejected in Seerr", self.last()["text"])
        self.assertEqual(1, self.on("2027-06-01"))

    def test_waiting_survives_seerr_being_down(self):
        self.set_clock("2027-03-01")
        self.film_released(("US", 4, "2027-03-16"))
        self.announce(1)
        details = ("GET", "/api/v1/movie/693134")
        self.world.fail[details] = (500, {})
        self.tap("Remind me")
        self.assertIn("couldn't check the dates", self.last()["text"])
        self.world.fail.clear()
        self.tap("Remind me")
        self.world.fail[("POST", "/api/v1/request/1/approve")] = (500, {})
        self.tap("Approve now")
        self.assertIn("didn't work", self.last()["text"])
        self.assertIn("📅 Change", self.buttons())
        self.world.fail[details] = (500, {})
        before = self.world.count(*details)
        self.on("2027-03-23")
        self.assertEqual(1, self.on("2027-03-23"))
        self.assertEqual(before + 1, self.world.count(*details))
        self.world.fail.clear()
        self.bot.retry.clear()
        self.assertEqual(2, self.on("2027-03-23"))

    def test_status_lists_what_waits(self):
        self.set_clock("2027-03-01")
        self.film_released(("US", 4, "2027-03-16"))
        self.announce(1)
        self.tap("Remind me")
        self.send("ℹ️ Status")
        self.assertEqual("I'm running. Requests waiting for you: 0.\n\n🔔 Waiting for later\n"
                         "• Dune: Part Two (2024): 23 March", self.last()["text"])

    def test_request_asked_before_reminders_existed(self):
        self.announce(1)
        entry = self.bot.requests["1"]
        del entry["buttons"][1], entry["who"]
        self.bot.store.save()
        self.bot = self.start()
        self.bot.check_seerr()
        self.assertEqual(["✅ Approve", "🔔 Remind me", "❌ Reject"], self.buttons())
        self.tap("Remind me")
        self.assertIn("I'll ask you on", self.last()["text"])
        self.assertEqual(1, len(self.world.messages))

    def show_airing(self, status="Returning Series", **seasons):
        self.world.air_days = {int(s[1:]): days for s, days in seasons.items()}
        self.world.titles[("tv", 4588)].update(
            status=status, lastEpisodeToAir={"seasonNumber": 2},
            seasons=[{"seasonNumber": s} for s in self.world.air_days],
        )

    def test_reminder_for_each_episode(self):
        self.set_clock("2027-03-01")
        self.world.add_series()
        self.show_airing(s2=["2027-02-20", "2027-03-05", "2027-03-05", "2027-03-12"])
        self.announce(1, kind="tv", tmdb=4588)
        self.tap("Remind me")
        self.assertIn("Next: Season 2 E02, E03, on 7 March.", self.last()["text"])
        self.assertEqual(1, self.on("2027-03-06"))
        self.assertEqual(2, self.on("2027-03-07"))
        self.assertIn("🔔 Aired: Season 2 E02, E03.\n⏳ Requested by Ana.", self.last()["text"])
        self.assertEqual(2, self.on("2027-03-08"))

        self.tap("Approve")
        self.assertEqual(["🔍 Season 1", "🔍 Season 2", "🔕 Stop reminders"], self.buttons())
        self.assertEqual(3, self.on("2027-03-14"))
        self.assertIn("🔔 Aired: Season 2 E04.", self.last()["text"])
        self.assertEqual([], self.world.season_searches)
        self.assertEqual(0, self.world.count("GET", "/api/v1/tv/4588/season/1"))

        self.tap("Stop reminders")
        self.assertIn("🔔 Remind me of new episodes", self.buttons())
        self.show_airing(s2=["2027-03-20"])
        self.assertEqual(3, self.on("2027-03-22"))

    def test_reminders_on_an_approved_show_wait_for_the_pick(self):
        self.set_clock("2027-03-01")
        self.world.add_series()
        self.show_airing(s2=["2027-03-05"])
        self.world.season_releases = [season_release(1, season=2)]
        self.announce(1, kind="tv", tmdb=4588, seasons=(2,))
        self.tap("Approve")
        self.tap("Back")
        self.tap("Remind me of new episodes")
        self.assertIn("Next: Season 2 E01, on 7 March", self.last()["text"])
        self.tap("Season 2")
        self.assertEqual(1, self.on("2027-03-07"))
        self.assertIn("Pick a release", self.last()["text"])
        self.bot.listed["1"] -= bot_module.LIST_LIFE
        self.assertEqual(2, self.on("2027-03-07"))

    def test_show_without_dates_and_show_already_over(self):
        self.set_clock("2027-03-01")
        self.show_airing(s2=[None])
        self.announce(1, kind="tv", tmdb=4588, seasons=(2, 3))
        self.tap("Remind me")
        self.assertIn("No date for new episodes yet.", self.last()["text"])
        self.assertEqual(2, self.on("2027-03-31"))
        self.assertIn("Keep waiting?", self.last()["text"])

        self.show_airing("Ended", s2=["2020-01-01"])
        self.announce(2, kind="tv", tmdb=4588, seasons=(2,))
        self.tap("Remind me")
        self.assertIn("3 days", self.buttons())

    def test_season_whose_next_episode_is_listed_late(self):
        self.set_clock("2027-03-01")
        self.show_airing(s2=["2027-03-05"])
        self.announce(1, kind="tv", tmdb=4588, seasons=(2,))
        self.tap("Remind me")
        self.on("2027-03-07")
        self.on("2027-03-10")
        self.show_airing(s2=["2027-03-05", "2027-03-12"])
        self.assertEqual(3, self.on("2027-03-14"))
        self.on("2027-05-01")
        self.assertNotIn("follow", self.bot.requests["1"])

    def test_poster_is_a_photo_that_stays(self):
        poster = "https://image.tmdb.org/t/p/w780/dune.jpg"
        self.world.request(1)
        self.bot.check_seerr()
        self.assertEqual(poster, self.last()["photo"])
        self.tap("Approve")
        self.assertEqual(poster, self.last()["photo"])
        self.assertIn("Pick a release", self.last()["text"])
        self.assertEqual(1, len(self.world.messages))

    def test_list_of_titles_becomes_a_photo(self):
        self.search("dune")
        self.assertNotIn("photo", self.last())
        self.tap("Dune: Part Two")
        self.assertIn("/dune.jpg", self.last()["photo"])
        self.assertEqual(2, len(self.world.messages))

    def test_long_release_names_fit_under_the_poster(self):
        for r in self.world.releases:
            r.update(title="Dune & " * 40, rejected=True, rejections=["Not wanted " * 20],
                     languages=[{"name": "Spanish"}] * 20)
        self.request_and_approve()
        self.assertIn("photo", self.last())
        self.assertIn("<b>5.</b>", self.last()["text"])
        self.assertEqual(1, len(self.world.messages))

    def test_poster_telegram_cannot_use(self):
        self.world.bad_posters = True
        self.request_and_approve()
        self.assertNotIn("photo", self.last())
        self.assertIn("Pick a release", self.last()["text"])
        self.assertEqual(1, len(self.world.messages))

    def test_deleted_photo_is_sent_again(self):
        self.world.request(1)
        self.bot.check_seerr()
        button = self.last()["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        self.world.messages.clear()
        self.world.send_data(button)
        self.bot.step(0)
        self.assertIn("photo", self.last())
        self.assertIn("Pick a release", self.last()["text"])

    def test_title_without_a_poster(self):
        self.world.request(1, kind="tv", tmdb=4588)
        self.bot.check_seerr()
        self.assertNotIn("photo", self.last())

    def test_reject(self):
        self.world.request(1)
        self.bot.check_seerr()
        self.tap("Reject")
        self.assertEqual(3, self.world.seerr[1]["status"])
        self.assertEqual(0, self.world.count(*SEARCH))

    def test_request_is_announced_once(self):
        self.world.request(1)
        self.bot.check_seerr()
        self.bot.check_seerr()
        self.bot = self.start()
        self.bot.check_seerr()
        self.assertEqual(1, len(self.world.messages))

    def test_only_the_owner_is_obeyed(self):
        self.world.request(1)
        self.bot.check_seerr()
        self.tap("Approve", sender=666)
        self.world.add_update({"message": {"from": {"id": 666}, "chat": {"id": 666}, "text": "hi"}})
        self.bot.step(0)
        self.assertEqual(1, self.world.seerr[1]["status"])
        self.assertEqual(1, len(self.world.messages))
        self.assertEqual([], self.world.searched)

    def test_double_tap_acts_once(self):
        self.world.request(1)
        self.bot.check_seerr()
        self.world.tap("Approve")
        self.tap("Approve")
        self.assertEqual(1, self.world.count(*SEARCH))
        self.world.tap("1 ·")
        self.tap("2 ·")
        self.assertEqual(1, len(self.world.grabbed))

    def test_made_up_buttons_are_ignored(self):
        self.world.request(1)
        self.bot.check_seerr()
        for data in ("", "approve", "approve:1", "approve:1:", "approve:1:bad", "get:9:x:0"):
            self.world.send_data(data)
        self.bot.step(0)
        self.assertEqual(1, self.world.seerr[1]["status"])
        self.assertNotIn("Unexpected", self.logs.getvalue())

    def test_show_more_and_none(self):
        self.request_and_approve()
        self.tap("Show more (2)")
        self.assertIn("7 ·", " ".join(self.buttons()))
        self.assertEqual(1, self.world.count(*SEARCH))
        self.tap("None of these")
        self.assertEqual([], self.world.grabbed)
        self.assertEqual(["🔍 Search again", "🔔 Remind me later"], self.buttons())

    def test_other_films_are_hidden_and_rejected_releases_come_last(self):
        self.world.releases = [release(1, rejected=True), release(2, allowed=False),
                               release(3, movie=99), release(4)]
        self.request_and_approve()
        self.assertEqual(4, len(self.buttons()))
        self.assertTrue(self.buttons()[1].startswith("⚠️ 2 ·"))
        self.tap("1 ·")
        self.assertEqual("guid-4", self.world.grabbed[0]["guid"])

    def test_no_star_when_every_release_breaks_the_rules(self):
        self.world.releases = [release(1, rejected=True), release(2, rejected=True)]
        self.request_and_approve()
        self.assertNotIn("⭐", self.last()["text"])
        self.assertTrue(self.buttons()[0].startswith("⚠️ 1 ·"))

    def test_nothing_found(self):
        self.world.releases = []
        self.request_and_approve()
        self.assertIn("No releases found", self.last()["text"])
        self.tap("Search again")
        self.assertEqual(2, self.world.count(*SEARCH))

    def test_no_search_if_already_downloading_or_in_library(self):
        self.world.queue = [{"id": 1}]
        self.request_and_approve()
        self.assertIn("Already downloading", self.last()["text"])
        self.assertEqual(0, self.world.count(*SEARCH))

    def test_film_that_never_reaches_radarr(self):
        self.world.reaches_radarr = False
        self.request_and_approve()
        self.assertIn("hasn't reached Radarr", self.last()["text"])
        self.assertEqual(0, self.world.count(*SEARCH))

    def test_old_list_offers_a_new_search(self):
        self.request_and_approve()
        self.world.fail[GRAB] = (404, {})
        self.tap("1 ·")
        self.assertIn("too old", self.last()["text"])

    def test_tracker_refuses_the_download(self):
        self.request_and_approve()
        self.world.fail[GRAB] = (409, {})
        self.tap("1 ·")
        self.assertIn("Not downloaded", self.last()["text"])
        self.tap("Back to the list")
        self.assertIn("Pick a release", self.last()["text"])
        self.assertEqual(1, self.world.count(*SEARCH))

    def test_unconfirmed_download_is_not_repeated(self):
        self.request_and_approve()
        self.world.fail[GRAB] = (500, {})
        self.tap("1 ·")
        self.assertIn("may have started", self.last()["text"])
        self.assertEqual(1, self.world.count(*GRAB))

    def test_list_is_lost_on_restart_but_can_be_searched_again(self):
        self.request_and_approve()
        self.bot = self.start()
        self.tap("1 ·")
        self.assertEqual([], self.world.grabbed)
        self.assertIn("🔄 Search again", self.buttons())

    def test_stopped_while_searching_or_sending(self):
        self.request_and_approve()
        for state, text in (("searching", "interrupted"), ("sending", "may have started")):
            self.bot.requests["1"]["state"] = state
            self.bot.store.save()
            self.bot = self.start()
            self.assertIn(text, self.last()["text"])

    def test_decided_in_seerr(self):
        for number in (1, 2, 3):
            self.world.request(number)
        self.bot.check_seerr()
        self.world.seerr[1]["status"] = 2
        self.world.seerr[2]["status"] = 3
        del self.world.seerr[3]
        self.bot.check_seerr()
        texts = [self.world.messages[n]["text"] for n in (1, 2, 3)]
        self.assertIn("Approved in Seerr", texts[0])
        self.assertIn("Rejected in Seerr", texts[1])
        self.assertIn("Deleted in Seerr", texts[2])
        self.assertEqual(0, self.world.count(*SEARCH))

    def test_rejecting_what_was_just_approved_in_seerr(self):
        self.world.request(1)
        self.bot.check_seerr()
        self.world.seerr[1]["status"] = 2
        self.tap("Reject")
        self.assertIn("Approved in Seerr", self.last()["text"])

    def test_owners_own_request_waits_for_a_tap(self):
        self.world.request(1, status=2)
        self.bot.check_seerr()
        self.assertEqual({}, self.world.messages)
        self.world.request(2, status=2)
        self.world.movies[693134] = {"id": 7, "hasFile": False}
        self.bot.check_seerr()
        self.assertIn("already approved", self.last()["text"])
        self.assertEqual(0, self.world.count(*SEARCH))
        self.tap("Find releases")
        self.assertIn("Pick a release", self.last()["text"])

    def approve_show(self, seasons=(1,)):
        self.world.request(1, kind="tv", tmdb=4588, seasons=seasons)
        self.bot.check_seerr()
        self.tap("Approve")

    def test_one_season_from_request_to_download(self):
        self.world.add_series()
        self.approve_show()
        self.assertIn("ER (1994)", self.last()["text"])
        self.assertIn("Full season · WEBDL-1080p", self.last()["text"])
        self.assertEqual([1], self.world.season_searches)
        self.assertEqual([], self.world.grabbed)
        self.tap("1 · Full season")
        self.assertEqual([{"guid": "guid-1", "indexerId": 1}], self.world.grabbed)
        self.assertIn("⬇️ Season 1: Full season", self.last()["text"])
        self.assertEqual(0, self.world.count("GET", "/api/v3/movie"))

    def test_each_season_is_searched_only_when_tapped(self):
        self.world.add_series()
        self.approve_show(seasons=(2, 1, 0))
        self.assertEqual(["🔍 Specials", "🔍 Season 1", "🔍 Season 2"], self.buttons())
        self.assertEqual([], self.world.season_searches)
        self.world.season_releases = [season_release(1, season=2)]
        self.tap("Season 2")
        self.assertEqual([2], self.world.season_searches)
        self.tap("Full season")
        self.world.season_releases = [season_release(5)]
        self.tap("Season 1")
        self.tap("Full season")
        self.assertIn("Season 2: Full season\n⬇️ Season 1: Full season", self.last()["text"])
        self.assertEqual(["guid-1", "guid-5"], [g["guid"] for g in self.world.grabbed])

    def test_several_episodes_from_one_search(self):
        self.world.add_series()
        self.world.season_releases = [season_release(2, [2]), season_release(1, [1]),
                                      season_release(3, [3, 4])]
        self.approve_show()
        self.assertEqual("⭐ 1 · E01 · WEBDL-1080p · 9.0 GB", self.buttons()[0])
        self.world.tap("1 ·")
        self.tap("1 ·")
        self.assertEqual(1, len(self.world.grabbed))
        self.assertEqual(3, len(self.buttons()))
        self.tap("3 · E03+E04")
        self.tap("Back")
        self.assertIn("Season 1: E01, E03+E04", self.last()["text"])
        self.assertEqual(["guid-1", "guid-3"], [g["guid"] for g in self.world.grabbed])
        self.assertEqual([1], self.world.season_searches)

    def test_season_lists_leave_out_other_shows_and_seasons(self):
        self.world.add_series()
        self.world.season_releases = [
            season_release(1, season=2), season_release(2, series=99),
            season_release(3, downloadAllowed=False), season_release(4, [1]),
            season_release(5, rejected=True), season_release(6),
            season_release(7, seasonNumbers=[1, 2, 3], rejected=True),
        ]
        self.approve_show()
        self.assertEqual(
            ["⭐ 1 · Full season", "2 · E01", "⚠️ 3 · Full season", "⚠️ 4 · Seasons 1-3", "Back"],
            [" · ".join(b.split(" · ")[:2]) for b in self.buttons()],
        )

    def test_film_is_marked_once_in_the_library(self):
        self.request_and_approve()
        self.tap("1 ·")
        self.bot.check_downloads()
        self.assertIn("Downloading", self.last()["text"])
        self.world.movies[693134]["hasFile"] = True
        self.bot = self.start()
        self.bot.check_downloads()
        self.assertIn("✅ Downloaded, in the library", self.last()["text"])
        self.assertEqual(1, len(self.world.messages))
        edits = self.world.count("POST", "/editMessageCaption")
        self.bot.check_downloads()
        self.assertEqual(edits, self.world.count("POST", "/editMessageCaption"))

    def test_season_is_marked_once_in_the_library(self):
        self.world.add_series()
        self.approve_show()
        self.tap("1 ·")
        self.world.add_series(files=9)
        self.bot.check_downloads()
        self.assertIn("⬇️ Season 1: Full season", self.last()["text"])
        self.world.add_series(files=10)
        self.bot.check_downloads()
        self.assertIn("✅ Season 1: Full season", self.last()["text"])
        self.assertNotIn("⬇️", self.last()["text"])

    def test_episodes_are_marked_one_by_one(self):
        self.world.add_series()
        self.world.season_releases = [season_release(1, [1]), season_release(2, [1]),
                                      season_release(3, [3, 4])]
        self.approve_show()
        for label in ("1 ·", "2 ·", "3 ·"):
            self.tap(label)
        self.world.episodes_filed = {1, 3}
        self.bot.check_downloads()
        self.assertIn("Pick a release", self.last()["text"])
        self.tap("Back")
        self.bot.check_downloads()
        self.assertIn("✅ Season 1: E01\n⬇️ Season 1: E03+E04", self.last()["text"])
        self.assertEqual(["🔍 Season 1"], self.buttons())

    def test_waits_until_sonarr_has_the_episodes(self):
        self.world.add_series(total=0)
        waits = []

        def sleep(seconds):
            waits.append(seconds)
            if len(waits) == 3:
                self.world.add_series()

        self.bot.sleep = sleep
        self.approve_show()
        self.assertEqual(3, len(waits))
        self.assertEqual([1], self.world.season_searches)

    def test_show_that_never_reaches_sonarr(self):
        self.approve_show()
        self.assertIn("Sonarr doesn't have Season 1 yet", self.last()["text"])
        self.assertEqual([], self.world.season_searches)
        self.assertEqual(["🔍 Season 1"], self.buttons())

    def test_season_already_in_the_library(self):
        self.world.add_series(files=10)
        self.approve_show()
        self.assertIn("already in the library", self.last()["text"])
        self.assertEqual([], self.world.season_searches)

    def test_season_already_downloading_needs_another_tap(self):
        self.world.add_series()
        self.world.season_queue = [{"seasonNumber": 1}, {"seasonNumber": 1}, {"seasonNumber": 2}]
        self.approve_show()
        self.assertIn("2 episodes already downloading", self.last()["text"])
        self.assertEqual([], self.world.season_searches)
        self.tap("Search anyway")
        self.assertEqual([1], self.world.season_searches)

    def test_unconfirmed_season_names_sonarr(self):
        self.world.add_series()
        self.approve_show()
        self.world.fail[GRAB] = (500, {})
        self.tap("1 ·")
        self.assertIn("Check Sonarr first", self.last()["text"])
        self.assertEqual(["🔍 Season 1"], self.buttons())

    def test_owners_own_show_waits_for_a_tap(self):
        self.bot.check_seerr()
        self.world.add_series()
        self.world.request(1, kind="tv", tmdb=4588, status=2, seasons=(2,))
        self.bot.check_seerr()
        self.assertIn("already approved", self.last()["text"])
        self.assertEqual(["🔍 Season 2"], self.buttons())
        self.assertEqual([], self.world.season_searches)

    def test_message_is_sent_later_if_telegram_fails(self):
        self.world.request(1)
        self.world.fail[("POST", "/sendPhoto")] = (500, {})
        self.bot.check_seerr()
        self.assertEqual({}, self.world.messages)
        self.world.fail.clear()
        self.bot.check_seerr()
        self.assertEqual(1, len(self.world.messages))

    def test_seerr_outage_is_told_once(self):
        listing = ("GET", "/api/v1/request")
        self.world.fail[listing] = (500, {})
        self.addCleanup(setattr, bot_module, "OUTAGE_ALERT_AFTER", bot_module.OUTAGE_ALERT_AFTER)
        bot_module.OUTAGE_ALERT_AFTER = 0
        self.bot.check_seerr()
        self.bot.check_seerr()
        self.assertEqual(1, len(self.world.messages))
        self.world.fail.clear()
        self.bot.check_seerr()
        self.assertIn("back", self.last()["text"])

    def test_waiting_for_taps_does_not_delay_the_next_check(self):
        self.addCleanup(setattr, bot_module, "SEERR_INTERVAL", bot_module.SEERR_INTERVAL)
        bot_module.SEERR_INTERVAL = 10
        waits = []

        def step(timeout=bot_module.LONG_POLL):
            waits.append(timeout)
            raise SystemExit

        self.bot.step = step
        with self.assertRaises(SystemExit):
            self.bot.run()
        self.assertLessEqual(waits[0], 10)

    def test_redirects_are_refused(self):
        self.world.fail[("GET", "/api/v1/request")] = (302, {})
        with self.assertRaises(ApiError):
            self.bot.sync()
        self.assertEqual(0, self.world.count("GET", "/stolen"))

    def test_secrets_stay_out_of_logs_and_state(self):
        self.request_and_approve()
        self.world.close()
        self.bot.guarded(self.bot.step, 0)
        self.bot.guarded(self.bot.check_seerr)
        with open(self.state) as file:
            written = self.logs.getvalue() + file.read()
        self.assertIn("no answer", written)
        for secret in (TOKEN, SEERR_KEY, RADARR_KEY, SONARR_KEY, "guid-"):
            self.assertNotIn(secret, written)

    def test_addresses_accepted_in_the_settings(self):
        for good in ("http://radarr:7878", "http://10.0.0.2:7878/", "https://example.com/radarr"):
            self.assertTrue(re.fullmatch(bot_module.ADDRESS, good), good)
        for bad in ("", "radarr:7878", "http://user:pass@radarr", "http://radarr/?apikey=1"):
            self.assertFalse(re.fullmatch(bot_module.ADDRESS, bad), bad)

    def test_the_real_program_runs_and_stops(self):
        self.world.request(1)
        program = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot.py")
        process = subprocess.Popen([sys.executable, program], stderr=subprocess.PIPE, env={
            "TELEGRAM_URL": self.world.url, "TELEGRAM_BOT_TOKEN": TOKEN,
            "TELEGRAM_OWNER_ID": str(OWNER), "SEERR_URL": self.world.url,
            "SEERR_API_KEY": SEERR_KEY, "RADARR_URL": self.world.url,
            "RADARR_API_KEY": RADARR_KEY, "SONARR_URL": self.world.url,
            "SONARR_API_KEY": SONARR_KEY, "STATE_FILE": self.state,
        })
        self.addCleanup(process.stderr.close)
        self.addCleanup(process.kill)
        self.wait_until(lambda: self.world.messages)
        self.world.tap("Approve")
        self.wait_until(lambda: "Pick a release" in self.last()["text"])
        self.world.tap("1 ·")
        self.wait_until(lambda: "Downloading" in self.last()["text"])
        process.terminate()
        self.assertEqual(0, process.wait(10))
        self.assertEqual(1, len(self.world.grabbed))

    def wait_until(self, condition):
        deadline = time.monotonic() + 10
        while not condition():
            self.assertLess(time.monotonic(), deadline, "Timed out")
            time.sleep(0.02)


if __name__ == "__main__":
    unittest.main()
