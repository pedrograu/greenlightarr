import json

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
        self.assertIn("<b>Dune: Part Two (2024)</b>\n🔵 <b>Pick a release</b>\n\n"
                      "<b>⭐ 1.</b> 1080p WEB · 1.0 GB · Spanish, English · Paper Tracker\n<i>Dune.Part.Two.1&lt;x&gt;</i>\n\n"
                      "<b>2.</b> 1080p WEB · 2.0 GB · Spanish, English · Paper Tracker\n<i>Dune.Part.Two.2&lt;x&gt;</i>\n\n",
                      self.last()["text"])
        self.assertNotIn("seeders", self.last()["text"])
        self.assertEqual(["⭐ 1 · 1080p WEB · 1.0 GB", "2 · 1080p WEB · 2.0 GB"], self.buttons()[:2])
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

    def test_quality_and_language(self):
        self.world.releases = [
            release(1, "Remux-2160p"), release(2, "Bluray-1080p Remux"), release(3, "DVD"),
            {**release(4, "HDTV-720p"), "languages": []},
        ]
        self.request_and_approve()
        self.assertEqual(
            ["⭐ 1 · 2160p Remux · 1.0 GB", "2 · 1080p Bluray Remux · 2.0 GB", "3 · DVD · 3.0 GB",
             "4 · 720p HDTV · 4.0 GB"], self.buttons()[:4])
        self.assertIn("\n<b>4.</b> 720p HDTV · 4.0 GB · Unknown language · Paper", self.last()["text"])

    def test_other_films_are_hidden_and_rejected_releases_come_last(self):
        self.world.releases = [release(1, rejected=True), release(2, allowed=False),
                               release(3, movie=99), release(4)]
        self.request_and_approve()
        self.assertEqual(["⭐ 1 · 1080p WEB · 4.0 GB", "⚠️ 2 · 1080p WEB · 1.0 GB", "🔔 Later"],
                         self.buttons())
        self.assertTrue(self.last()["text"].endswith("<i>Dune.Part.Two.1&lt;x&gt;</i>\n⚠️ Not wanted"))
        self.tap("4.0 GB")
        self.assertEqual("guid-4", self.world.grabbed[0]["guid"])

    def test_no_star_when_every_release_breaks_the_rules(self):
        self.world.releases = [release(1, rejected=True), release(2, rejected=True)]
        self.request_and_approve()
        self.assertNotIn("⭐", " ".join(self.buttons()))
        self.assertTrue(self.last()["text"].endswith("\n⚠️ Not wanted"))
        self.assertTrue(self.buttons()[0].startswith("⚠️ 1 · 1080p"))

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
        self.assertEqual("⭐ 1 · Full season · 1080p · 1.0 GB", self.buttons()[0])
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
        self.assertEqual("⭐ 1 · E01 · 1080p · 1.0 GB", self.buttons()[0])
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
            ["⭐ 1 · Full season", "2 · E01", "⚠️ 3 · Full season", "⚠️ 4 · Seasons 1-3", "🔔 Later"],
            [" · ".join(b.split(" · ")[:2]) for b in self.buttons()],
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
        self.assertIn("</b>\n🔵 <b>Season 1 · Pick a release</b>\n✅ E01, E02\n🆕 E03\n\n"
                      "<b>⭐ 1.</b> Full season · 1080p · 5.0 GB", self.last()["text"])
        self.assertTrue(self.last()["text"].endswith("\n⚠️ Wrong &lt;language&gt;"))
        self.assertEqual(
            ["⭐ 1 · Full season · 1080p · 5.0 GB", "2 · E03 · 1080p · 4.0 GB",
             "⚠️ 3 · E02+E03 · 1080p · 6.0 GB", "🔁 Other versions of E01, E02"], self.buttons()[:-1])

        self.tap("Other versions")
        self.assertIn("🔵 <b>Season 1 · Other versions</b>", self.last()["text"])
        self.assertIn("\n⚠️ German &amp; English wanted", self.last()["text"])
        self.assertEqual(["1 · E01 · 1080p · 2.0 GB", "⚠️ 2 · E02 · 1080p · 3.0 GB",
                          "Back to the new ones"], self.buttons()[:-1])
        self.tap("2.0 GB")
        self.assertEqual("guid-2", self.world.grabbed[0]["guid"])
        self.assertIn("⚠️ 1 · E02", self.buttons()[0])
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

    def other_versions(self, *releases):
        """Those offered when every episode is on disk."""
        self.world.season_releases = list(releases)
        if not self.bot.entries:
            self.world.add_series()
            self.approve_show()
        self.bot.downloads.search("1", 1, "other")
        return [b.split(" · ")[-1] for b in self.buttons() if " GB" in b]

    def test_release_downloaded_before_is_not_offered(self):
        self.world.episodes_filed = set(range(1, 11))
        self.world.filed(1, [1])
        self.world.filed(2, [1])  # replaces it
        self.world.sent(3, [1], "downloadFailed")
        self.world.sent(4, [1])
        releases = [season_release(1, [1]),
                    season_release(2, [1], quality={"quality": {"name": "WEBDL-2160p"}}),
                    *(season_release(n, [1]) for n in (3, 4, 5))]
        self.assertEqual(["3.0 GB", "4.0 GB", "5.0 GB"], self.other_versions(*releases))
        self.world.episodes_filed.remove(1)  # deleted from disk
        self.tap("Later")
        self.bot.downloads.search("1", 1)
        self.assertEqual(5, sum(" GB" in b for b in self.buttons()))

    def test_season_pack_downloaded_before(self):
        self.world.episodes_filed = set(range(1, 11))
        self.world.filed(1, [1, 2, 3])
        self.world.filed(2, [3])
        pack = season_release(1)
        self.assertEqual(["3.0 GB"], self.other_versions(pack, season_release(3)))
        self.world.episodes_filed.remove(2)
        self.bot.downloads.search("1", 1)
        self.assertEqual("⭐ 1 · Full season · 1080p · 1.0 GB", self.buttons()[0])

    def test_no_other_versions(self):
        self.world.episodes_filed = set(range(1, 11))
        self.world.filed(1, [1])
        self.assertEqual([], self.other_versions(season_release(1, [1])))
        self.assertEqual("<b>ER (1994)</b>\n✅ <b>No other versions</b>\n✅ E01-E10", self.last()["text"])
        self.assertEqual(["Back"], self.buttons())
        searches = len(self.world.season_searches)
        self.tap("Back")
        self.assertEqual(["🔍 Season 1"], self.buttons())
        self.assertEqual(searches, len(self.world.season_searches))
        self.assertEqual([], self.other_versions())  # the indexers found nothing at all
        self.assertIn("🔴 <b>Season 1 · No releases found</b>", self.last()["text"])

    def name_releases(self, *names, **more):
        """An approved show with a poster, whose list has these releases."""
        self.world.titles[("tv", 4588)]["posterPath"] = "/er.jpg"
        self.world.add_series()
        self.world.season_releases = [
            season_release(9, [3], title=name, **more) for name in names]
        self.approve_show()

    def test_releases_that_differ_only_in_the_name(self):
        names = [f"Paper.Harbour.S01E03.2160p.WEB-DL.{hdr}.DDP5.1.Atmos.H.265-MADEUP"
                 for hdr in ("HDR10", "DV")]
        self.name_releases(*names)
        for number, name in (("⭐ 1", names[0]), ("2", names[1])):
            self.assertIn(f"\n\n<b>{number}.</b> E03 · 1080p · 9.0 GB · Spanish, English · Paper Tracker\n<i>{name}</i>",
                          self.last()["text"])
        self.assertEqual(["⭐ 1 · E03 · 1080p · 9.0 GB", "2 · E03 · 1080p · 9.0 GB"], self.buttons()[:2])

    def test_long_list_stays_under_the_caption_limit(self):
        names = [f"Paper.Harbour.S01E03.{'Long.' * 28}{n}-MADEUP" for n in range(1, 8)]
        self.name_releases(*names)
        self.assertIn("photo", self.last())  # the fake Telegram refuses a longer caption
        shown = [name for name in names if f"<i>{name}</i>" in self.last()["text"]]
        self.assertEqual(names[:len(shown)], shown)
        self.assertIn(len(shown), (3, 4))
        self.assertEqual(f"Show more ({7 - len(shown)})", self.buttons()[len(shown)])
        self.tap("Show more")
        self.assertIn(f"\n\n<b>{len(shown) + 1}.</b> E03", self.last()["text"])
        self.assertIn(f"<i>{names[len(shown)]}</i>", self.last()["text"])
        self.assertTrue(self.buttons()[0].startswith(f"{len(shown) + 1} · E03"))

    def test_very_long_names_lose_what_they_repeat_first(self):
        long = "Long." * 58
        self.name_releases(*(f"Paper.Harbour.2026.S01E03.{long}{n}-MADEUP" for n in range(1, 6)))
        self.assertIn(f"<i>…{long}2-MADEUP</i>", self.last()["text"])
        self.assertNotIn("Paper.Harbour", self.last()["text"])
        self.world.season_releases = [
            season_release(1, [3], title=f"[{group}] Paper Harbour - S01E03 {long}")
            for group in ("One", "Two", "Three")]
        self.bot.downloads.search("1", 1)
        self.assertIn("<i>[One] Paper", self.last()["text"])  # else both would look the same
        self.assertIn("<i>[Two] Paper", self.last()["text"])
        self.world.season_releases = [season_release(1, [3], title="Paper.Harbour.S01E03." + "x" * 2000)]
        self.bot.downloads.search("1", 1)
        self.assertRegex(self.last()["text"], r"<i>…x{500,}…</i>$")
        self.assertEqual("⭐ 1 · E03 · 1080p · 1.0 GB", self.buttons()[0])

    def test_name_links_to_its_page_on_the_tracker(self):
        page = "https://tracker.example.com/t?id=1&name=\"a\"<b>"
        cases = [
            ({"infoUrl": page, "indexer": "Paper Tracker (API) (Prowlarr)"}, "Paper Tracker",
             '<a href="https://tracker.example.com/t?id=1&amp;name=&quot;a&quot;&lt;b&gt;">{}</a>'),
            ({"infoUrl": "http://tin.example.org/2", "indexer": "Tin (Two) Tracker"},
             "Tin (Two) Tracker", '<a href="http://tin.example.org/2">{}</a>'),
            ({"infoUrl": None, "indexer": "(API)"}, "(API)", "<i>{}</i>"),
            ({"infoUrl": "magnet:?xt=1"}, "Paper Tracker", "<i>{}</i>"),
            ({"infoUrl": "javascript:alert(1)//http://x"}, "Paper Tracker", "<i>{}</i>"),
        ]
        self.world.releases = [{**release(n), "title": "Paper & <Harbour> \"1\"", **more}
                               for n, (more, *_) in enumerate(cases, 1)]
        self.request_and_approve()
        blocks = self.last()["text"].split("\n\n")[1:]
        for block, (_, tracker, link) in zip(blocks, cases, strict=True):
            about, name = block.split("\n")
            self.assertTrue(about.endswith(f" · {tracker}"), about)
            self.assertEqual(link.format("Paper &amp; &lt;Harbour&gt; &quot;1&quot;"), name)
        self.assertNotIn("Tracker", " ".join(self.buttons()))

    def test_addresses_that_may_hold_a_key_are_never_shown(self):
        secret = "https://tracker.example.com/get/personal-key"
        self.world.releases = [
            {**release(1), "infoUrl": secret, "downloadUrl": secret},
            {**release(2), "infoUrl": secret, "guid": secret},
            {**release(3), "infoUrl": "https://tracker.example.com/3", "downloadUrl": secret},
        ]
        self.request_and_approve()
        self.tap("3.0 GB")
        with open(self.state) as file:
            written = json.dumps(list(self.world.messages.values())) + self.logs.getvalue() + file.read()
        self.assertNotIn("personal-key", written)

    def test_addresses_do_not_count_towards_the_caption_limit(self):
        self.world.releases = [
            {**release(n), "infoUrl": f"https://tracker.example.com/{n}?" + "a=1&" * 200}
            for n in range(1, 6)]
        self.request_and_approve()
        self.assertIn("photo", self.last())
        self.assertEqual(5, self.last()["text"].count("<a href="))

    def test_names_are_whole_without_a_poster(self):
        name = "Paper.Harbour.S01E03." + "Long." * 100
        self.world.add_series()
        self.world.season_releases = [season_release(n, [3], title=name + str(n)) for n in range(1, 6)]
        self.approve_show()
        self.assertEqual(5, self.last()["text"].count(name))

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
