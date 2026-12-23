from greenlightarr.downloads import LIST_LIFE

from .common import BotCase, SEARCH
from .fakes import release, season_release


class RemindersTest(BotCase):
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
        self.bot.reminders.retry.clear()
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
        entry = self.bot.entries["1"]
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
        self.bot.downloads.listed["1"] -= LIST_LIFE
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
        self.assertNotIn("follow", self.bot.entries["1"])
