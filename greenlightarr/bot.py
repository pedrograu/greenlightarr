"""The loop that reads taps and checks the services, and where each tap goes."""

import json
import math
import re
import time
import traceback

from .api import ApiError, log
from .chat import ASK_TITLE, SEARCH_BUTTON, STATUS_BUTTON, Chat
from .downloads import Downloads
from .lookup import Lookup
from .reminders import Reminders
from .requests import LATER, Requests

SEERR_INTERVAL = 30
LONG_POLL = 25
OUTAGE_ALERT_AFTER = 600


class Bot:
    def __init__(self, telegram, seerr, radarr, sonarr, owner, store, sleep=time.sleep):
        self.telegram, self.owner, self.store, self.sleep = telegram, owner, store, sleep
        self.entries = store.data["requests"]
        self.chat = Chat(telegram, owner, store)
        self.requests = Requests(seerr, sonarr, self.chat, store)
        self.downloads = Downloads(radarr, sonarr, self.chat, self.requests, store, sleep)
        self.reminders = Reminders(seerr, self.chat, self.requests, self.downloads, store)
        self.lookup = Lookup(seerr, self.chat, self.requests)
        self.asking = False  # Search was tapped, so the next text is a title
        self.seerr_down_since = None
        self.outage_told = False

    def read(self, text):
        """Text is a title only right after Search, so nothing is looked up by accident."""
        text = text.strip()
        asking, self.asking = self.asking, False
        if text == SEARCH_BUTTON:
            self.asking = True
            self.chat.say("Which title? Send the name of a film or show.", ASK_TITLE)
        elif text == STATUS_BUTTON or text.startswith("/"):
            waiting = sum(e["state"] == "pending" for e in self.entries.values())
            text = f"I'm running. Requests waiting for you: {waiting}."
            self.chat.say("\n".join([text, *self.reminders.waiting_list()]))
        elif asking and text:
            self.lookup.look_up(text[:100])
        else:
            self.chat.say(f"Tap {SEARCH_BUTTON} to look up a title.")

    def handle(self, update):
        source = update.get("callback_query") or update.get("message") or {}
        sender = (source.get("from") or {}).get("id")
        if sender != self.owner:
            log(f"Ignored a message from Telegram user {sender}")
            return
        if "callback_query" in update:
            self.tap(source)
        elif (source.get("chat") or {}).get("id") == self.owner:
            self.read(source.get("text") or "")

    def tap(self, callback):
        action, key, nonce, *extra = (callback.get("data") or "").split(":") + [""] * 2
        if action in ("pick", "clear"):
            matches = self.lookup.matches
            current = bool(matches) and bool(nonce) and matches["nonce"] == nonce
        else:
            entry = self.entries.get(key)
            current = bool(entry) and bool(nonce) and entry.get("nonce") == nonce
        answer = {"callback_query_id": callback["id"]}
        if not current:
            answer["text"] = "That button is out of date."
        try:
            self.telegram.call("POST", "/answerCallbackQuery", body=answer)
        except ApiError as error:
            log(f"Tap not acknowledged ({error})")
        if not current:
            return
        if action == "pick":
            self.lookup.pick(int(extra[0]))
        elif action == "clear":
            self.lookup.clear(extra[0])
        elif action == "get":
            self.downloads.get(key, int(extra[0]))
        elif action == "more":
            self.downloads.choose(key, int(extra[0]), other=extra[1] == "other")
        elif action == "search" and extra[0]:
            self.downloads.search(key, int(extra[0]), extra[1])
        elif action == "delay":
            self.reminders.remind(key, int(extra[0]))
        elif action == "snooze":
            self.reminders.snooze(key, int(extra[0]))
        elif action == "times":
            self.reminders.offer_times(key)
        elif action == "back":
            self.reminders.back(key)
        elif action == "search":
            self.downloads.search(key, skip=extra[1])
        elif action == "another":
            self.downloads.search(key, skip="another")
        elif action == "keep":
            self.downloads.downloading(key)
        elif action == "retry":
            self.downloads.retry(key)
        elif action == "delete":
            self.requests.delete(key)
        elif action == "approve":
            self.downloads.approve(key)
        elif action == "reject":
            self.requests.reject(key)
        elif action == "leave":
            self.downloads.leave(key)
        elif action == "remind":
            self.reminders.remind(key)
        elif action == "unfollow":
            self.reminders.unfollow(key)

    def updates(self, timeout):
        query = {
            "offset": self.store.data["offset"],
            "timeout": timeout,
            "allowed_updates": json.dumps(["message", "callback_query"]),
        }
        return self.telegram.call("GET", "/getUpdates", query, timeout=timeout + 10)["result"]

    def recover(self):
        for key, entry in list(self.entries.items()):
            if entry["state"] == "new":
                del self.entries[key]
            elif entry["state"] == "searching":
                self.downloads.interrupted(key)
            elif entry["state"] == "sending":
                self.downloads.unsure(key)
            elif entry["state"] == "downloading" and not entry.get("buttons"):
                # Sent by a version without a way out of a stuck download.
                size = re.search(r"[\d.]+ GB", entry["text"])
                self.downloads.downloading(key, size[0] if size else "")
            elif entry["state"] in ("pending", "approved"):
                if entry["state"] == "pending" and "🔵" not in entry.get("question", ""):
                    self.requests.set_question(key)  # asked by a version with other words
                if not entry.get("ended"):
                    self.add_remind_button(key)

    def add_remind_button(self, key):
        """For messages sent by a version without reminders."""
        entry = self.entries[key]
        actions = {row[0]["callback_data"].split(":")[0] for row in entry.get("buttons") or []}
        if not actions or actions & {"remind", "unfollow", "snooze", "delay", "retry", "delete"}:
            return
        button = {"text": LATER[0], "callback_data": f"remind:{key}:{entry['nonce']}"}
        entry["buttons"].insert(1 if entry["type"] == "movie" else len(entry["buttons"]), [button])
        entry["undelivered"] = True
        self.store.save()

    def check_seerr(self):
        for key, entry in list(self.entries.items()):
            if entry.get("undelivered"):
                self.chat.deliver(key)
        try:
            self.requests.sync()
        except ApiError as error:
            log(f"Seerr check failed ({error})")
            self.seerr_down_since = self.seerr_down_since or time.monotonic()
            down_for = time.monotonic() - self.seerr_down_since
            if down_for >= OUTAGE_ALERT_AFTER and not self.outage_told:
                self.chat.say("🔴 I can't reach Seerr, so new requests won't show up here.")
                self.outage_told = True
            return
        self.seerr_down_since = None
        if self.outage_told:
            self.chat.say("✅ Seerr is back.")
            self.outage_told = False

    def step(self, timeout=LONG_POLL):
        for update in self.updates(timeout):
            # Saved first: after a crash a tap is lost, never repeated.
            self.store.data["offset"] = update["update_id"] + 1
            self.store.save()
            self.guarded(self.handle, update)

    def guarded(self, action, *args):
        try:
            action(*args)
            return True
        except ApiError as error:
            log(str(error))
        except Exception as error:
            # Only the place and the type: the text of an error could hold private data.
            place = "".join(traceback.format_tb(error.__traceback__))
            log(f"Unexpected {type(error).__name__}\n{place}")
        return False

    def run(self):
        log("Started")
        self.recover()
        next_check = 0
        while True:
            if time.monotonic() >= next_check:
                self.guarded(self.check_seerr)
                self.guarded(self.downloads.check)
                self.guarded(self.reminders.check)
                next_check = time.monotonic() + SEERR_INTERVAL
            # A full wait could run past the next check.
            until_check = math.ceil(next_check - time.monotonic())
            if not self.guarded(self.step, max(0, min(LONG_POLL, until_check))):
                self.sleep(10)
