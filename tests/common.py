"""What every test starts from: a bot connected to a `World`."""

import contextlib
import io
import os
import tempfile
import unittest
from datetime import datetime, timedelta

from greenlightarr import clock
from greenlightarr.api import Api
from greenlightarr.bot import Bot
from greenlightarr.store import Store

from .fakes import OWNER, RADARR_KEY, SEERR_KEY, SONARR_KEY, TOKEN, World, release

SEARCH = ("GET", "/api/v3/release")
GRAB = ("POST", "/api/v3/release")


class BotCase(unittest.TestCase):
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
        self.addCleanup(self.check_icons)

    def check_icons(self):
        """Every message about a title says where it stands right under the title."""
        for message in self.world.messages.values():
            title, _, rest = message["text"].partition("\n")
            if title.startswith("<b>"):
                self.assertIn(rest[:1], ("🔵", "⏳", "✅", "🔴", "❌"), message["text"])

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

    def set_clock(self, day, hour=12):
        moment = datetime.fromisoformat(day) + timedelta(hours=hour)
        self.addCleanup(setattr, clock, "now", clock.now)
        clock.now = lambda: moment

    def on(self, day, hour=12):
        """What the bot does that day without being asked."""
        self.set_clock(day, hour)
        self.bot.check_seerr()
        self.bot.downloads.check()
        self.bot.reminders.check()
        return len(self.world.messages)

    def approve_show(self, seasons=(1,)):
        self.world.request(1, kind="tv", tmdb=4588, seasons=seasons)
        self.bot.check_seerr()
        self.tap("Approve")
