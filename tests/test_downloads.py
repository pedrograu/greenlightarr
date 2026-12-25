from .common import BotCase, GRAB, SEARCH
from .fakes import release, season_release


class DownloadsTest(BotCase):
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

    def test_no_search_if_already_downloading(self):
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

    def test_release_on_disk_is_marked_and_not_offered(self):
        cutoff = "Existing file meets cutoff: 1080p and 2160p (HDTV-1080p, WEBDL-1080p, Bluray-1080p)"
        had = {"rejected": True, "rejections": [cutoff]}
        self.world.add_series(files=1)
        self.world.season_releases = [
            season_release(1, [1], **had), season_release(2, [1], **had),
            season_release(3, [1], rejected=True, rejections=[cutoff, "Not enough seeders: 0"]),
            season_release(4, [2]),
        ]
        self.world.filed(1, [1])
        self.approve_show()
        rows = self.last()["text"].split("\n\n")[-4:]
        self.assertEqual(
            ["<i>Dune.Part.Two.4&lt;x&gt;</i>", "✅ Downloaded", "⚠️ Have another version",
             "⚠️ Not enough seeders: 0"],
            [row.split("\n")[-1] for row in rows],
        )
        self.assertEqual(["⭐ 1 · E02", "⚠️ 3 · E01", "⚠️ 4 · E01", "Back"],
                         [" · ".join(b.split(" · ")[:2]) for b in self.buttons()])
        self.tap("3 ·")
        self.assertEqual("guid-2", self.world.grabbed[0]["guid"])

    def test_replaced_release_is_offered_again(self):
        self.world.add_series(files=1)
        self.world.season_releases = [season_release(1, [1]), season_release(2, [1])]
        self.world.filed(1, [1])
        self.world.filed(2, [1])
        self.approve_show()
        self.assertEqual(1, self.last()["text"].count("✅ Downloaded"))
        self.assertTrue(self.last()["text"].endswith("✅ Downloaded"))
        self.assertTrue(self.buttons()[0].startswith("⭐ 1 · E01"))
        self.assertEqual(2, len(self.buttons()))

    def test_season_pack_is_on_disk_until_an_episode_is_replaced(self):
        self.world.add_series(files=3)
        self.world.season_releases = [season_release(1), season_release(2, [3])]
        self.world.filed(1, [1, 2, 3])
        self.approve_show()
        self.assertEqual(1, self.last()["text"].count("✅ Downloaded"))
        self.assertTrue(self.buttons()[0].startswith("2 · E03"))
        self.tap("Back")
        self.world.filed(2, [3])
        self.tap("Season 1")
        self.assertTrue(self.last()["text"].endswith("✅ Downloaded"))
        self.assertTrue(self.buttons()[0].startswith("⭐ 1 · Full season"))

    def test_film_in_the_library_is_not_searched(self):
        self.world.reaches_radarr = False
        self.world.movies[693134] = {"id": 7, "hasFile": True}
        self.request_and_approve()
        self.assertIn("✅ Already in the library.", self.last()["text"])
        self.assertEqual([], self.buttons())
        self.assertEqual(0, self.world.count(*SEARCH))

    def test_film_is_marked_once_in_the_library(self):
        self.request_and_approve()
        self.tap("1 ·")
        self.bot.downloads.check()
        self.assertIn("Downloading", self.last()["text"])
        self.world.movies[693134]["hasFile"] = True
        self.bot = self.start()
        self.bot.downloads.check()
        self.assertIn("✅ Downloaded, in the library", self.last()["text"])
        self.assertEqual(1, len(self.world.messages))
        edits = self.world.count("POST", "/editMessageCaption")
        self.bot.downloads.check()
        self.assertEqual(edits, self.world.count("POST", "/editMessageCaption"))

    def test_season_is_marked_once_in_the_library(self):
        self.world.add_series()
        self.approve_show()
        self.tap("1 ·")
        self.world.add_series(files=9)
        self.bot.downloads.check()
        self.assertIn("⬇️ Season 1: Full season", self.last()["text"])
        self.world.add_series(files=10)
        self.bot.downloads.check()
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
        self.bot.downloads.check()
        self.assertIn("Pick a release", self.last()["text"])
        self.tap("Back")
        self.bot.downloads.check()
        self.assertIn("✅ Season 1: E01\n⬇️ Season 1: E03+E04", self.last()["text"])
        self.assertEqual(["🔍 Season 1"], self.buttons())

    def test_waits_until_sonarr_has_the_episodes(self):
        self.world.add_series(total=0)
        waits = []

        def sleep(seconds):
            waits.append(seconds)
            if len(waits) == 3:
                self.world.add_series()

        self.bot.downloads.sleep = sleep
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
