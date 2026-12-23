from .common import BotCase, SEARCH


class RequestsTest(BotCase):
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

    def test_owners_own_show_waits_for_a_tap(self):
        self.bot.check_seerr()
        self.world.add_series()
        self.world.request(1, kind="tv", tmdb=4588, status=2, seasons=(2,))
        self.bot.check_seerr()
        self.assertIn("already approved", self.last()["text"])
        self.assertEqual(["🔍 Season 2"], self.buttons())
        self.assertEqual([], self.world.season_searches)
