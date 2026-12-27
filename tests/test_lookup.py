from .common import BotCase, SEARCH


class LookupTest(BotCase):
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
        self.assertIn("<b>Dune: Part Two (2024)</b>\n🔵 <b>Requested</b>", self.last()["text"])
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
        self.assertEqual(["✅ Approve", "🔔 Later", "❌ Reject"], self.buttons())
        self.tap("Approve")
        self.assertEqual(2, self.world.seerr[1]["status"])

    def test_title_already_requested(self):
        self.world.request(5)
        self.search("dune")
        self.tap("Dune: Part Two")
        self.assertIn("⏳ <b>Already requested", self.last()["text"])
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

    def test_failed_request_that_blocks_a_film(self):
        self.world.request(5, status=4)
        self.world.search_results[0]["mediaInfo"] = {"status": 3}  # what Seerr leaves it as
        self.search("dune")
        self.assertIn("🔴 🎬 <b>Dune: Part Two (2024)</b> · Its request failed", self.last()["text"])
        self.tap("Dune: Part Two")
        self.assertEqual("<b>Dune: Part Two (2024)</b>\n🔴 <b>An earlier request failed</b>\n"
                         "It blocks a new one.\n👉 Delete it, then request the title again.",
                         self.last()["text"])
        self.world.fail[("DELETE", "/api/v1/request/5")] = (401, {})
        self.tap("Delete old request")
        self.assertIn("Seerr didn't allow it", self.last()["text"])
        self.world.fail.clear()
        self.world.tap("Delete old request")
        self.tap("Delete old request")
        self.assertEqual([5], self.world.deleted)
        self.assertIn("✅ <b>Old request deleted</b>", self.last()["text"])
        self.assertEqual([], self.buttons())
        self.world.search_results[0]["mediaInfo"] = {"status": 1}
        self.search("dune")
        self.tap("Dune: Part Two")
        self.assertIn("🔵 <b>Requested</b>", self.last()["text"])

    def test_failed_request_that_blocks_a_show(self):
        self.world.request(5, kind="tv", tmdb=4588, status=4)
        self.search("er")
        self.tap("ER (1994)")
        self.assertIn("An earlier request failed", self.last()["text"])
        self.world.seerr[5]["status"] = 2  # retried in Seerr before the tap
        self.tap("Delete old request")
        self.assertEqual([], self.world.deleted)
        self.assertIn("wasn't deleted", self.last()["text"])

    def test_requests_that_have_not_failed_are_never_offered_for_deletion(self):
        self.world.request(5, kind="tv", tmdb=4588, status=2)
        self.world.request(6, kind="tv", tmdb=4588, status=4, seasons=(1,))
        self.search("er")
        self.tap("ER (1994)")
        self.assertIn("Nothing left to request", self.last()["text"])
        self.assertEqual([], self.buttons())
        self.world.seerr[6]["seasons"].append({"seasonNumber": 3})
        self.search("er")
        self.tap("ER (1994)")
        self.tap("Delete old request")
        self.assertEqual([6], self.world.deleted)

    def test_failed_requests_cannot_be_checked(self):
        self.world.request(5, status=4)
        self.world.search_results[0]["mediaInfo"] = {"status": 3}
        self.world.fail[("GET", "/api/v1/request")] = (500, {})
        self.search("dune")
        self.assertIn("⏳ 🎬 <b>Dune: Part Two (2024)</b> · Requested", self.last()["text"])
