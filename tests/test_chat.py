from .common import BotCase


class ChatTest(BotCase):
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

    def test_long_texts_fit_under_the_poster(self):
        self.world.titles[("movie", 693134)]["title"] = "Dune & " * 60
        for n, r in enumerate(self.world.releases):
            r.update(rejected=True, rejections=[f"Not wanted {n} & " * 20],
                     languages=[{"name": "Spanish"}] * 20)
        self.request_and_approve()
        self.assertIn("photo", self.last())
        self.assertEqual(5, self.last()["text"].count("⚠️"))
        self.assertIn("Spanish, Spanish +18", self.last()["text"])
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

    def test_message_is_sent_later_if_telegram_fails(self):
        self.world.request(1)
        self.world.fail[("POST", "/sendPhoto")] = (500, {})
        self.bot.check_seerr()
        self.assertEqual({}, self.world.messages)
        self.world.fail.clear()
        self.bot.check_seerr()
        self.assertEqual(1, len(self.world.messages))
