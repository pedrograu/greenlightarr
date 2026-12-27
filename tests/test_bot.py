import os
import re
import subprocess
import sys
import time

from greenlightarr import bot as bot_module
from greenlightarr.__main__ import ADDRESS
from greenlightarr.api import ApiError

from .common import BotCase, SEARCH
from .fakes import OWNER, RADARR_KEY, SEERR_KEY, SONARR_KEY, TOKEN


class BotTest(BotCase):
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
        self.world.tap("1.0 GB")
        self.tap("2.0 GB")
        self.assertEqual(1, len(self.world.grabbed))

    def test_made_up_buttons_are_ignored(self):
        self.world.request(1)
        self.bot.check_seerr()
        for data in ("", "approve", "approve:1", "approve:1:", "approve:1:bad", "get:9:x:0"):
            self.world.send_data(data)
        self.bot.step(0)
        self.assertEqual(1, self.world.seerr[1]["status"])
        self.assertNotIn("Unexpected", self.logs.getvalue())

    def test_stopped_while_searching_or_sending(self):
        self.request_and_approve()
        for state, text in (("searching", "interrupted"), ("sending", "may have started")):
            self.bot.entries["1"]["state"] = state
            self.bot.store.save()
            self.bot = self.start()
            self.assertIn(text, self.last()["text"])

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
            self.bot.requests.sync()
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
            self.assertTrue(re.fullmatch(ADDRESS, good), good)
        for bad in ("", "radarr:7878", "http://user:pass@radarr", "http://radarr/?apikey=1"):
            self.assertFalse(re.fullmatch(ADDRESS, bad), bad)

    def test_the_real_program_runs_and_stops(self):
        self.world.request(1)
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        program = [sys.executable, "-m", "greenlightarr"]
        process = subprocess.Popen(program, cwd=root, stderr=subprocess.PIPE, env={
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
        self.world.tap("1.0 GB")
        self.wait_until(lambda: "Downloading" in self.last()["text"])
        process.terminate()
        self.assertEqual(0, process.wait(10))
        self.assertEqual(1, len(self.world.grabbed))

    def wait_until(self, condition):
        deadline = time.monotonic() + 10
        while not condition():
            self.assertLess(time.monotonic(), deadline, "Timed out")
            time.sleep(0.02)
