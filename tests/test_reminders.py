from greenlightarr.downloads import LIST_LIFE

from .common import BotCase, SEARCH
from .fakes import release, season_release


class RemindersTest(BotCase):
    def test_film_waits_for_its_digital_date(self):
        self.set_clock("2026-12-23")
        self.film_released(("US", 3, "2026-12-16"))
        self.announce(1)
        self.tap("Later")
        self.assertIn("\n⏳ <b>Not out yet</b>\n📅 In cinemas: 16 December 2026\nNo digital date yet\n"
                      "🔔 Reminder: 14 February 2027, or sooner", self.last()["text"])
        self.assertEqual(["📅 Change", "✅ Approve now", "❌ Reject"], self.buttons())
        self.assertEqual(1, self.on("2027-02-13"))

        self.assertEqual(2, self.on("2027-02-14"))
        self.assertIn("🔵 <b>Still no digital date</b>\n📅 In cinemas: 16 December 2026\n"
                      "No digital date yet\nApprove? · Ana", self.last()["text"])
        self.assertEqual([], self.world.messages[1]["reply_markup"]["inline_keyboard"])
        self.assertEqual(2, self.on("2027-02-15"))
        self.tap("Later")
        self.assertIn("Reminder: 17 March 2027", self.last()["text"])

        self.film_released(("US", 4, "2027-03-16"))
        self.assertEqual(2, self.on("2027-03-02"))
        self.assertIn("⏳ <b>Not out yet</b>\n📅 On digital: 16 March 2027\n🔔 Reminder: 23 March 2027", self.last()["text"])
        self.assertEqual(2, self.on("2027-03-22"))
        self.assertEqual(2, self.on("2027-03-23", hour=8))
        self.assertEqual(3, self.on("2027-03-23", hour=9))
        self.assertIn("🔵 <b>Out on digital</b>\n📅 On digital: 16 March 2027\nApprove? · Ana", self.last()["text"])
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
        self.tap("Later")
        self.tap("Change")
        self.assertEqual(["On release day", "3 days after", "1 week after", "Back"], self.buttons())
        self.tap("Back")
        self.assertIn("🔔 Reminder: 23 March 2027", self.last()["text"])
        self.tap("Change")
        self.tap("On release day")
        self.assertIn("🔔 Reminder: 16 March 2027", self.last()["text"])
        self.assertEqual(2, self.on("2027-03-16"))

    def test_film_already_out_waits_for_a_chosen_time(self):
        self.set_clock("2027-03-01")
        self.film_released(("US", 4, "2026-01-01"))
        self.announce(1)
        self.tap("Later")
        self.assertEqual(["3 days", "1 week", "1 month", "Back"], self.buttons())
        self.tap("Back")
        self.assertIn("🔵 <b>Approve?</b> · Ana", self.last()["text"])
        self.tap("Later")
        self.tap("1 week")
        self.assertIn("⏳ <b>Waiting</b>\n📅 On digital: 1 January 2026\n🔔 Reminder: 8 March 2027", self.last()["text"])
        self.assertEqual(1, self.on("2027-03-07"))
        self.bot = self.start()
        self.assertEqual(2, self.on("2027-03-08"))
        self.assertIn("🔵 <b>You asked for a reminder</b>\n📅 On digital: 1 January 2026\nApprove?", self.last()["text"])

    def test_approved_film_without_a_good_release(self):
        self.set_clock("2027-03-01")
        self.film_released(("US", 4, "2026-01-01"))
        self.request_and_approve()
        self.tap("Later")
        self.tap("3 days")
        self.assertEqual(["📅 Change", "🔍 Search now", "🔕 Stop waiting"], self.buttons())
        self.assertEqual(2, self.on("2027-03-04"))
        self.assertEqual(1, self.world.count(*SEARCH))
        self.tap("Find releases")
        self.assertEqual(2, self.world.count(*SEARCH))

    def test_decision_in_seerr_ends_the_wait(self):
        self.set_clock("2027-03-01")
        self.announce(1)
        self.tap("Later")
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
        self.tap("Later")
        self.assertIn("dates couldn't be checked", self.last()["text"])
        self.world.fail.clear()
        self.tap("Later")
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
        self.tap("Later")
        self.send("ℹ️ Status")
        self.assertEqual("I'm running. Requests waiting for you: 0.\n\n🔔 Waiting for later\n"
                         "• Dune: Part Two (2024): 23 March 2027", self.last()["text"])

    def test_request_asked_before_reminders_existed(self):
        self.announce(1)
        entry = self.bot.entries["1"]
        del entry["buttons"][1], entry["who"]
        self.bot.store.save()
        self.bot = self.start()
        self.bot.check_seerr()
        self.assertEqual(["✅ Approve", "🔔 Later", "❌ Reject"], self.buttons())
        self.tap("Later")
        self.assertIn("🔔 Reminder: ", self.last()["text"])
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
        self.tap("Later")
        self.assertIn("⏳ <b>Waiting for the next episode</b>\n📅 Next: Season 2 E02, E03, 5 March 2027\n"
                      "🔔 Reminder: 7 March 2027", self.last()["text"])
        self.assertEqual(1, self.on("2027-03-06"))
        self.assertEqual(2, self.on("2027-03-07"))
        self.assertIn("🔵 <b>New episodes: Season 2 E02, E03</b>\nApprove? · Ana", self.last()["text"])
        self.assertEqual(2, self.on("2027-03-08"))

        self.tap("Approve")
        self.assertEqual(["🔍 Season 1", "🔍 Season 2", "🔕 Stop reminders"], self.buttons())
        self.assertEqual(3, self.on("2027-03-14"))
        self.assertIn("🔵 <b>New episode: Season 2 E04</b>", self.last()["text"])
        self.assertEqual([], self.world.season_searches)
        self.assertEqual(0, self.world.count("GET", "/api/v1/tv/4588/season/1"))

        self.tap("Stop reminders")
        self.assertIn("🔔 Later", self.buttons())
        self.show_airing(s2=["2027-03-20"])
        self.assertEqual(3, self.on("2027-03-22"))

    def follow_show(self, days, **entry):
        """An approved show with reminders, as the first version that had them left it."""
        self.set_clock("2027-03-01")
        self.world.add_series()
        self.show_airing(s2=days)
        self.announce(1, kind="tv", tmdb=4588, seasons=(2,))
        self.world.seerr[1]["status"] = 2
        self.bot.entries["1"].update(
            state="approved", nonce="0ld", text="<b>ER (1994)</b>\n🔔 I'll remind you",
            follow={"told": "2027-02-27", "over": False, "note": "Season 2 E01, 7 March"},
            buttons=[[{"text": "🔍 Season 2", "callback_data": "search:1:0ld:2"}],
                     [{"text": "🔕 Stop reminders", "callback_data": "unfollow:1:0ld"}]], **entry)
        self.bot.store.save()
        self.bot = self.start()

    def test_no_reminder_of_episodes_on_disk(self):
        self.follow_show(["2027-03-05", "2027-03-05", "2027-03-12", "2027-03-19"])
        self.world.episodes_filed = {1, 2}
        self.assertEqual(1, self.on("2027-03-07"))
        self.assertEqual("2027-03-05", self.bot.entries["1"]["follow"]["told"])
        self.world.episodes_filed = {1, 2, 4}
        self.assertEqual(2, self.on("2027-03-21"))
        self.assertEqual("<b>ER (1994)</b>\n🔵 <b>New episode: E03</b>\n✅ E01, E02, E04",
                         self.last()["text"])
        self.assertEqual(["🔍 Find E03", "🔕 Stop reminders"], self.buttons())
        self.assertEqual([], self.world.season_searches)
        self.world.season_releases = [season_release(3, [3], season=2)]
        self.tap("Find E03")
        self.assertEqual([2], self.world.season_searches)

    def test_reminder_waits_until_sonarr_answers(self):
        self.follow_show(["2027-03-05", "2027-03-12"])
        for path in ("series", "episode"):
            self.world.fail = {("GET", f"/api/v3/{path}"): (500, {})}
            self.bot.reminders.retry.clear()
            self.assertEqual(1, self.on("2027-03-07"))
        self.bot = self.start()
        self.world.fail.clear()
        self.assertEqual(2, self.on("2027-03-07"))
        self.assertIn("New episode: E01", self.last()["text"])

    def test_dates_on_screen_follow_without_a_new_message(self):
        self.set_clock("2027-03-01")
        self.world.add_series()
        self.show_airing(s2=["2027-03-05", "2027-03-12"])
        self.announce(1, kind="tv", tmdb=4588, seasons=(2, 3))
        self.tap("Approve")
        self.tap("Later")
        self.assertIn("📅 Next: Season 2 E01, 5 March 2027", self.last()["text"])
        self.world.episodes_filed = {1}
        self.assertEqual(1, self.on("2027-03-07"))
        self.assertIn("📅 Next: Season 2 E02, 12 March 2027\n🔔 Reminder: 14 March 2027",
                      self.last()["text"])
        self.assertEqual(2, self.on("2027-03-14"))
        self.assertIn("✅ Season 2: E01", self.last()["text"])
        self.assertEqual(["🔍 Season 3"], self.buttons()[1:2])
        self.assertEqual("🔍 Find Season 2: E02", self.buttons()[0])

    def test_reminders_on_an_approved_show_wait_for_the_pick(self):
        self.set_clock("2027-03-01")
        self.world.add_series()
        self.show_airing(s2=["2027-03-05"])
        self.world.season_releases = [season_release(1, season=2)]
        self.announce(1, kind="tv", tmdb=4588, seasons=(2,))
        self.tap("Approve")
        self.tap("Later")
        self.assertIn("📅 Next: E01, 5 March 2027\n🔔 Reminder: 7 March 2027", self.last()["text"])
        self.tap("Season 2")
        self.assertEqual(1, self.on("2027-03-07"))
        self.assertIn("Pick a release", self.last()["text"])
        self.bot.downloads.listed["1"] -= LIST_LIFE
        self.assertEqual(2, self.on("2027-03-07"))

    def test_show_without_dates_and_show_already_over(self):
        self.set_clock("2027-03-01")
        self.show_airing(s2=[None])
        self.announce(1, kind="tv", tmdb=4588, seasons=(2, 3))
        self.tap("Later")
        self.assertIn("⏳ <b>Not out yet</b>\n📅 No dates yet", self.last()["text"])
        self.assertEqual(2, self.on("2027-03-31"))
        self.assertIn("Still no date for new episodes", self.last()["text"])

        self.show_airing("Ended", s2=["2020-01-01"])
        self.announce(2, kind="tv", tmdb=4588, seasons=(2,))
        self.tap("Later")
        self.assertIn("3 days", self.buttons())

    def test_season_whose_next_episode_is_listed_late(self):
        self.set_clock("2027-03-01")
        self.show_airing(s2=["2027-03-05"])
        self.announce(1, kind="tv", tmdb=4588, seasons=(2,))
        self.tap("Later")
        self.on("2027-03-07")
        self.on("2027-03-10")
        self.show_airing(s2=["2027-03-05", "2027-03-12"])
        self.assertEqual(3, self.on("2027-03-14"))
        self.on("2027-05-01")
        self.assertNotIn("follow", self.bot.entries["1"])
