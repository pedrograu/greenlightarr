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
        self.assertEqual("<b>Dune: Part Two (2024)</b>\n🔵 <b>Pick a release</b>", self.last()["text"])
        self.assertEqual(["⭐ 1080p WEB · 1.0 GB · Spanish, English",
                          "1080p WEB · 2.0 GB · Spanish, English"], self.buttons()[:2])
        self.assertEqual("🔔 Later", self.buttons()[-1])
        self.assertEqual([], self.world.grabbed)

        self.tap("2.0 GB")
        self.assertEqual([{"guid": "guid-2", "indexerId": 1}], self.world.grabbed)
        self.assertIn("\n⏳ <b>Downloading</b> · 2.0 GB", self.last()["text"])
        self.assertEqual(1, len(self.world.messages))

    def test_show_more_and_come_back_to_the_list(self):
        self.request_and_approve()
        self.tap("Show more (2)")
        self.assertIn("7.0 GB", " ".join(self.buttons()))
        self.film_released(("US", 4, "2024-04-16"))
        self.tap("Later")
        self.assertIn("When do I remind you?", self.last()["text"])
        self.tap("Back")
        self.assertIn("1.0 GB", self.buttons()[0])
        self.assertEqual(1, self.world.count(*SEARCH))
        self.assertEqual([], self.world.grabbed)

    def test_quality_and_language_on_the_buttons(self):
        self.world.releases = [
            release(1, "Remux-2160p"), release(2, "Bluray-1080p Remux"), release(3, "DVD"),
            {**release(4, "HDTV-720p"), "languages": []},
        ]
        self.request_and_approve()
        self.assertEqual(
            ["⭐ 2160p Remux · 1.0 GB · Spanish, English", "1080p Bluray Remux · 2.0 GB · Spanish, English",
             "DVD · 3.0 GB · Spanish, English", "720p HDTV · 4.0 GB · Unknown language"],
            self.buttons()[:4],
        )

    def test_other_films_are_hidden_and_rejected_releases_come_last(self):
        self.world.releases = [release(1, rejected=True), release(2, allowed=False),
                               release(3, movie=99), release(4)]
        self.request_and_approve()
        self.assertEqual(["⭐ 1080p WEB · 4.0 GB · Spanish, English",
                          "⚠️ 1080p WEB · 1.0 GB · Spanish, English", "🔔 Later"], self.buttons())
        self.assertIn("\n⚠️ 1080p WEB · 1.0 GB: Not wanted", self.last()["text"])
        self.tap("4.0 GB")
        self.assertEqual("guid-4", self.world.grabbed[0]["guid"])

    def test_no_star_when_every_release_breaks_the_rules(self):
        self.world.releases = [release(1, rejected=True), release(2, rejected=True)]
        self.request_and_approve()
        self.assertNotIn("⭐", " ".join(self.buttons()))
        self.assertTrue(self.last()["text"].endswith("\n⚠️ Not wanted"))
        self.assertTrue(self.buttons()[0].startswith("⚠️ 1080p"))

    def test_nothing_found(self):
        self.world.releases = []
        self.request_and_approve()
        self.assertIn("🔴 <b>No releases found</b>", self.last()["text"])
        self.assertEqual(["🔔 Later", "🔄 Search again"], self.buttons())
        self.tap("Search again")
        self.assertEqual(2, self.world.count(*SEARCH))

    def test_no_search_if_already_downloading(self):
        self.world.queue = [{"id": 1}]
        self.request_and_approve()
        self.assertTrue(self.last()["text"].endswith("\n⏳ <b>Downloading</b>"))
        self.assertEqual(0, self.world.count(*SEARCH))

    def test_film_that_never_reaches_radarr(self):
        self.world.reaches_radarr = False
        self.request_and_approve()
        self.assertIn("Not in Radarr yet", self.last()["text"])
        self.assertEqual(0, self.world.count(*SEARCH))

    def test_old_list_offers_a_new_search(self):
        self.request_and_approve()
        self.world.fail[GRAB] = (404, {})
        self.tap("1.0 GB")
        self.assertIn("too old", self.last()["text"])

    def test_tracker_refuses_the_download(self):
        self.request_and_approve()
        self.world.fail[GRAB] = (409, {})
        self.tap("1.0 GB")
        self.assertIn("Not downloaded", self.last()["text"])
        self.tap("Back to the list")
        self.assertIn("Pick a release", self.last()["text"])
        self.assertEqual(1, self.world.count(*SEARCH))

    def test_unconfirmed_download_is_not_repeated(self):
        self.request_and_approve()
        self.world.fail[GRAB] = (500, {})
        self.tap("1.0 GB")
        self.assertIn("may have started", self.last()["text"])
        self.assertEqual(1, self.world.count(*GRAB))

    def test_list_is_lost_on_restart_but_can_be_searched_again(self):
        self.request_and_approve()
        self.bot = self.start()
        self.tap("1.0 GB")
        self.assertEqual([], self.world.grabbed)
        self.assertIn("🔄 Search again", self.buttons())

    def test_one_season_from_request_to_download(self):
        self.world.add_series()
        self.approve_show()
        self.assertIn("ER (1994)", self.last()["text"])
        self.assertEqual("⭐ Full season · 1080p · 1.0 GB · Spanish, English", self.buttons()[0])
        self.assertEqual([1], self.world.season_searches)
        self.assertEqual([], self.world.grabbed)
        self.tap("Full season")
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
        self.assertIn("⏳ <b>Downloading</b>\n⬇️ Season 2: Full season\n⬇️ Season 1: Full season", self.last()["text"])
        self.assertEqual(["guid-1", "guid-5"], [g["guid"] for g in self.world.grabbed])

    def test_several_episodes_from_one_search(self):
        self.world.add_series()
        self.world.season_releases = [season_release(2, [2]), season_release(1, [1]),
                                      season_release(3, [3, 4])]
        self.approve_show()
        self.assertEqual("⭐ E01 · 1080p · 1.0 GB · Spanish, English", self.buttons()[0])
        self.world.tap("1.0 GB")
        self.tap("1.0 GB")
        self.assertEqual(1, len(self.world.grabbed))
        self.assertEqual(4, len(self.buttons()))
        self.tap("E03+E04")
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
            ["⭐ Full season", "E01", "⚠️ Full season", "⚠️ Seasons 1-3", "🔔 Later"],
            [b.split(" · ")[0] for b in self.buttons()],
        )

    def test_only_missing_episodes_are_offered(self):
        cutoff = "Existing file meets cutoff: 1080p and 2160p (HDTV-1080p, WEBDL-1080p, Bluray-1080p)"
        had = {"rejected": True, "rejections": [cutoff]}
        self.world.add_series()
        self.world.sonarr_days = {n: "2999-01-03" for n in range(4, 11)}
        self.world.season_releases = [
            season_release(1, [1], **had), season_release(2, [1], **had),
            season_release(3, [2], rejected=True, rejections=[cutoff, "German & English wanted"]),
            season_release(4, [3]), season_release(5, **had),
            season_release(6, [2, 3], rejected=True, rejections=["Wrong <language>"]),
        ]
        self.world.filed(1, [1, 2])
        self.approve_show()
        self.assertTrue(self.last()["text"].endswith(
            "</b>\n🔵 <b>Season 1 · Pick a release</b>\n✅ E01, E02\n🆕 E03\n"
            "⚠️ E02+E03 · 1080p · 6.0 GB: Wrong &lt;language&gt;"))
        self.assertEqual(
            ["⭐ Full season · 1080p · 5.0 GB", "E03 · 1080p · 4.0 GB", "⚠️ E02+E03 · 1080p · 6.0 GB",
             "🔁 Other versions of E01, E02"], [b.split(" · Spanish")[0] for b in self.buttons()[:-1]])

        self.tap("Other versions")
        self.assertIn("🔵 <b>Season 1 · Other versions</b>", self.last()["text"])
        self.assertIn("\n⚠️ E02 · 1080p · 3.0 GB: German &amp; English wanted", self.last()["text"])
        self.assertEqual(["E01 · 1080p · 2.0 GB", "⚠️ E02 · 1080p · 3.0 GB", "Back to the new ones"],
                         [b.split(" · Spanish")[0] for b in self.buttons()[:-1]])
        self.tap("2.0 GB")
        self.assertEqual("guid-2", self.world.grabbed[0]["guid"])
        self.assertEqual("⚠️ E02", self.buttons()[0].split(" · ")[0])
        self.tap("Back to the new")
        self.tap("4.0 GB")
        self.assertIn("⏳ <b>Downloading</b>\n⬇️ Season 1: E01, E03", self.last()["text"])
        self.assertEqual([1], self.world.season_searches)

    def test_other_versions_in_several_pages(self):
        self.world.add_series()
        self.world.episodes_filed = {1}
        self.world.season_releases = [season_release(n, [1]) for n in range(1, 8)]
        self.approve_show()
        self.assertIn("🔴 <b>Season 1 · No releases found</b>\n✅ E01\n🆕 E02-E10", self.last()["text"])
        self.assertEqual(["🔔 Later", "🔄 Search again", "🔁 Other versions of E01"], self.buttons())
        self.tap("Other versions")
        self.assertNotIn("⭐", self.buttons()[0])
        self.tap("Show more (2)")
        self.world.fail[GRAB] = (409, {})
        self.tap("7.0 GB")
        self.world.fail.clear()
        self.tap("Back to the list")
        self.tap("7.0 GB")
        self.assertIn("E01 · 1080p · 6.0 GB", self.buttons()[0])
        self.assertEqual(1, len(self.world.season_searches))

    def test_every_episode_so_far_is_on_disk(self):
        self.set_clock("2026-12-27")
        self.world.add_series()
        self.world.sonarr_days = {n: None for n in range(4, 11)} | {3: "2027-01-03"}
        self.world.episodes_filed = {1, 2}
        self.world.season_releases = [season_release(1, [1])]
        self.world.titles[("tv", 4588)]["status"] = "Returning Series"
        self.approve_show()
        self.assertEqual("<b>ER (1994)</b>\n✅ <b>You have every episode so far</b>\n"
                         "📅 Next: E03, 3 January 2027", self.last()["text"])
        self.assertEqual(["🔁 Other versions", "🔔 Later"], self.buttons())
        self.bot.entries["1"]["follow"] = {"told": "2026-12-25"}
        self.bot.downloads.search("1", 1)
        self.assertTrue(self.last()["text"].endswith("\n🔔 Reminder: 5 January 2027"))
        self.assertEqual(["🔁 Other versions", "🔕 Stop reminders"], self.buttons())
        self.assertEqual([], self.world.season_searches)
        self.tap("Other versions")
        self.assertEqual([1], self.world.season_searches)
        self.assertIn("E01 · 1080p · 1.0 GB", self.buttons()[0])

    def test_season_that_has_not_started(self):
        self.world.add_series()
        self.world.sonarr_days = {n: "2999-01-03" for n in range(1, 11)}
        self.approve_show(seasons=(1, 2))
        self.tap("Season 1")
        self.assertIn("⏳ <b>Not out yet</b>\nSeason 1\n📅 Next: Season 1 E01-E10, 3 January 2999",
                      self.last()["text"])
        self.assertEqual([], self.world.season_searches)
        self.assertEqual(["🔍 Search anyway", "Back"], self.buttons())
        self.tap("Search anyway")
        self.assertEqual([1], self.world.season_searches)

    def test_release_on_disk_is_named_and_not_offered(self):
        self.world.add_series()
        self.world.season_releases = [season_release(1), season_release(2, [3]), season_release(3, [3])]
        self.world.filed(1, range(1, 11))
        self.approve_show()
        self.assertEqual("🔁 Other versions", self.buttons()[0])
        self.tap("Other versions")
        self.assertTrue(self.last()["text"].endswith("\nOn disk: Full season · 1080p · 1.0 GB"))
        self.assertEqual(3, len(self.buttons()))
        self.assertIn("E03 · 1080p · 2.0 GB", self.buttons()[0])
        self.world.filed(2, [3])  # so the pack is no longer whole
        self.bot.downloads.search("1", 1, "other")
        self.assertTrue(self.last()["text"].endswith("\nOn disk: E03 · 1080p · 2.0 GB"))
        self.assertIn("Full season", self.buttons()[0])

    def test_film_in_the_library_is_not_searched(self):
        self.world.reaches_radarr = False
        self.world.movies[693134] = {"id": 7, "hasFile": True}
        self.request_and_approve()
        self.assertIn("✅ <b>In the library</b>", self.last()["text"])
        self.assertEqual([], self.buttons())
        self.assertEqual(0, self.world.count(*SEARCH))

    def test_film_is_marked_once_in_the_library(self):
        self.request_and_approve()
        self.tap("1.0 GB")
        self.bot.downloads.check()
        self.assertIn("Downloading", self.last()["text"])
        self.world.movies[693134]["hasFile"] = True
        self.bot = self.start()
        self.bot.downloads.check()
        self.assertIn("✅ <b>In the library</b>", self.last()["text"])
        self.assertEqual(1, len(self.world.messages))
        edits = self.world.count("POST", "/editMessageCaption")
        self.bot.downloads.check()
        self.assertEqual(edits, self.world.count("POST", "/editMessageCaption"))

    def test_season_is_marked_once_in_the_library(self):
        self.world.add_series()
        self.approve_show()
        self.tap("1.0 GB")
        self.world.add_series(files=9)
        self.bot.downloads.check()
        self.assertIn("⬇️ Season 1: Full season", self.last()["text"])
        self.world.add_series(files=10)
        self.bot.downloads.check()
        self.assertIn("✅ <b>In the library</b>\n✅ Season 1: Full season", self.last()["text"])
        self.assertNotIn("⬇️", self.last()["text"])

    def test_episodes_are_marked_one_by_one(self):
        self.world.add_series()
        self.world.season_releases = [season_release(1, [1]), season_release(2, [1]),
                                      season_release(3, [3, 4])]
        self.approve_show()
        self.tap("1.0 GB")
        self.assertIn("🔁 Other versions of E01", self.buttons())
        self.world.episodes_filed = {1, 3}
        self.bot.downloads.check()
        self.assertIn("Pick a release", self.last()["text"])
        self.assertIn("\n⬇️ E01 · 1080p · 1.0 GB", self.last()["text"])
        self.tap("3.0 GB")
        self.assertIn("⏳ <b>Downloading</b>\n⬇️ Season 1: E01, E03+E04", self.last()["text"])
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
        self.assertIn("⏳ <b>Not in Sonarr yet</b>\nSeason 1 hasn't", self.last()["text"])
        self.assertEqual([], self.world.season_searches)
        self.assertEqual(["🔔 Later", "🔄 Try again"], self.buttons())

    def test_season_already_in_the_library(self):
        self.world.add_series()
        self.world.episodes_filed = set(range(1, 11))
        self.approve_show()
        self.assertTrue(self.last()["text"].endswith("✅ <b>You have every episode</b>"))
        self.assertEqual(["🔁 Other versions"], self.buttons())
        self.assertEqual([], self.world.season_searches)

    def test_season_already_downloading_needs_another_tap(self):
        self.world.add_series()
        self.world.season_queue = [{"seasonNumber": 1}, {"seasonNumber": 1}, {"seasonNumber": 2}]
        self.approve_show()
        self.assertIn("2 episodes already in Sonarr's queue", self.last()["text"])
        self.assertEqual([], self.world.season_searches)
        self.tap("Search anyway")
        self.assertEqual([1], self.world.season_searches)

    def test_unconfirmed_season_names_sonarr(self):
        self.world.add_series()
        self.approve_show()
        self.world.fail[GRAB] = (500, {})
        self.tap("1.0 GB")
        self.assertIn("Check Sonarr before", self.last()["text"])
        self.assertEqual(["🔔 Later", "🔄 Search again"], self.buttons())

    def test_failed_film_can_be_retried(self):
        self.world.unreachable = True
        self.request_and_approve()
        failed = ("\n🔴 <b>Didn't reach Radarr</b>\nSeerr couldn't add it.\n"
                  "👉 Retry. If it fails again, check that Radarr is running.")
        self.assertTrue(self.last()["text"].endswith(failed))
        self.bot = self.start()
        self.assertEqual(["🔄 Retry", "🗑️ Delete request"], self.buttons())
        self.tap("Retry")
        self.assertTrue(self.last()["text"].endswith(failed))
        self.world.unreachable = False
        self.tap("Retry")
        self.assertIn("Pick a release", self.last()["text"])
        self.assertEqual([], self.world.deleted)

    def test_request_that_failed_because_radarr_is_down(self):
        self.world.unreachable = True
        self.world.fail[("GET", "/api/v3/movie")] = (500, {})
        self.request_and_approve()
        self.assertIn("Didn't reach Radarr", self.last()["text"])
        self.world.seerr[1]["status"] = 2
        self.tap("Retry")  # it was retried in Seerr itself meanwhile
        self.assertIn("The search didn't work", self.last()["text"])

    def test_show_that_sonarr_does_not_know(self):
        self.world.unreachable = True
        self.world.known_shows = []
        self.approve_show()
        self.assertEqual("<b>ER (1994)</b>\n🔴 <b>Can't be downloaded</b>\nSonarr doesn't know this show."
                         "\n👉 Add it by hand in Sonarr, or delete the request.", self.last()["text"])
        self.assertEqual(["🗑️ Delete request"], self.buttons())
        self.bot = self.start()
        self.assertEqual(["🗑️ Delete request"], self.buttons())
        self.tap("Delete")
        self.assertEqual([1], self.world.deleted)
        self.assertIn("Request deleted", self.last()["text"])
        self.assertEqual([], self.buttons())
        deletes = [path for method, path in self.world.calls if method == "DELETE"]
        self.assertEqual(["/api/v1/request/1"], deletes)

    def test_an_error_does_not_prove_that_a_show_is_unknown(self):
        self.world.unreachable = True
        for problem in ({("GET", "/api/v3/series/lookup"): (503, {})}, {}):
            self.world.fail = problem
            self.world.seerr.clear()
            self.approve_show()
            self.assertIn("Didn't reach Sonarr", self.last()["text"])
            self.assertEqual(["🔄 Retry", "🗑️ Delete request"], self.buttons())
            self.bot.entries.clear()

    def test_seerr_refuses_to_retry_or_delete(self):
        self.world.unreachable = True
        self.request_and_approve()
        self.world.fail = {("POST", "/api/v1/request/1/retry"): (403, {}),
                           ("DELETE", "/api/v1/request/1"): (401, {})}
        for label in ("Retry", "Delete"):
            self.tap(label)
            self.assertIn("🔴 <b>Seerr didn't allow it</b>", self.last()["text"])
            self.assertEqual(["🔄 Retry", "🗑️ Delete request"], self.buttons())
        self.world.fail = {("DELETE", "/api/v1/request/1"): (500, {})}
        self.tap("Delete")
        self.assertIn("That didn't work", self.last()["text"])

    def test_only_a_failed_request_is_deleted(self):
        self.world.unreachable = True
        self.request_and_approve()
        self.world.seerr[1]["status"] = 2
        self.tap("Delete")
        self.assertEqual([], self.world.deleted)
        self.assertIn("Approved in Seerr", self.last()["text"])

    def test_stuck_download_has_a_way_out(self):
        self.request_and_approve()
        self.tap("1.0 GB")
        self.assertEqual(["🔍 Pick another"], self.buttons())
        self.world.queue = [{"id": 1, "size": 10**9, "errorMessage": "Stalled & <no> connections"}]
        self.tap("Pick another")
        self.assertIn("\n🔴 <b>Still in Radarr's queue</b>\nRadarr says: Stalled &amp; &lt;no&gt; "
                      "connections\n👉 Wait, or pick another release.", self.last()["text"])
        self.assertEqual(1, self.world.count(*SEARCH))
        self.tap("Keep waiting")
        self.assertIn("⏳ <b>Downloading</b> · 1.0 GB", self.last()["text"])
        self.world.queue = [{"id": 1}]
        self.tap("Pick another")
        self.assertNotIn("Radarr says", self.last()["text"])
        self.tap("Search anyway")
        self.assertEqual(2, self.world.count(*SEARCH))
        self.assertEqual("Keep waiting", self.buttons()[-1])
        self.tap("2.0 GB")
        self.assertEqual(["guid-1", "guid-2"], [g["guid"] for g in self.world.grabbed])
        self.assertIn("⏳ <b>Downloading</b> · 2.0 GB", self.last()["text"])

    def test_first_download_arrives_while_another_is_looked_for(self):
        self.request_and_approve()
        self.tap("1.0 GB")
        self.tap("Pick another")  # gone from Radarr's queue, so there's nothing to ask
        self.assertEqual(2, self.world.count(*SEARCH))
        self.bot.downloads.check()
        self.assertIn("Pick a release", self.last()["text"])
        self.world.movies[693134]["hasFile"] = True
        self.bot.downloads.check()
        self.assertIn("✅ <b>In the library</b>", self.last()["text"])
        self.assertEqual([], self.buttons())
