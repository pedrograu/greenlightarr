"""The messages in the Telegram chat."""

import html
import re
import secrets

from .api import ApiError, log

POSTERS = "https://image.tmdb.org/t/p/w780"
TEXT_LIMIT, CAPTION_LIMIT = 4096, 1024  # Telegram's, the second for the text under a picture

# Buttons kept under the chat, in place of the phone's keyboard. Each sends its own label.
SEARCH_BUTTON, STATUS_BUTTON = "🔍 Search", "ℹ️ Status"
KEYBOARD = {
    "keyboard": [[{"text": SEARCH_BUTTON}, {"text": STATUS_BUTTON}]],
    "is_persistent": True,
    "resize_keyboard": True,
}
# Not force_reply: it would take the buttons' place, and the list of titles can't bring them back.
ASK_TITLE = {**KEYBOARD, "input_field_placeholder": "Title of a film or show"}


def short(text, length):
    return text if len(text) <= length else text[: length - 1] + "…"


class Chat:
    def __init__(self, telegram, owner, store):
        self.telegram, self.owner, self.store = telegram, owner, store
        self.entries = store.data["requests"]

    def show(self, key, state, text, buttons=()):
        """Saved before it is sent, so a message that fails to go out is sent later."""
        entry = self.entries[key]
        nonce = secrets.token_hex(4)
        if state != "waiting":
            entry.pop("wait", None)  # any other step ends the wait
        if state == "done":
            entry.pop("follow", None)
        entry.update(
            state=state,
            nonce=nonce,
            undelivered=True,
            text=self.with_title(entry, text),
            buttons=[
                [{"text": label, "callback_data": ":".join([action, key, nonce, *map(str, extra)])}]
                for label, action, *extra in buttons
            ],
        )
        self.store.save()
        self.deliver(key)

    def with_title(self, entry, text):
        return f"<b>{html.escape(short(entry['title'], 200))}</b>\n{text}"

    def fits(self, key, text):
        """Telegram counts the text without its HTML, and most emoji as two."""
        entry = self.entries[key]
        limit = CAPTION_LIMIT if entry.get("poster") or entry.get("photo") else TEXT_LIMIT
        plain = html.unescape(re.sub(r"<[^>]+>", "", self.with_title(entry, text)))
        return len(plain.encode("utf-16-le")) // 2 <= limit

    def deliver(self, key):
        entry = self.entries[key]
        try:
            try:
                self.send_entry(entry)
            except ApiError as error:
                if error.status != 400 or not entry.get("poster"):
                    raise
                # The buttons matter more than a poster Telegram can't use.
                log(f"Request {key}: sent without its poster ({error})")
                entry["poster"] = None
                self.send_entry(entry)
        except ApiError as error:
            log(f"Request {key}: message not sent, will retry ({error})")
            return
        entry["undelivered"] = False
        self.store.save()

    def send_entry(self, entry):
        """A photo with the text as its caption, or only text for a title without a poster."""
        common = {
            "chat_id": self.owner, "reply_markup": {"inline_keyboard": entry["buttons"]},
        }
        text = {"text": entry["text"], "parse_mode": "HTML",
                "link_preview_options": {"is_disabled": True}}
        caption = {"caption": entry["text"], "parse_mode": "HTML"}
        # Telegram downloads the poster itself.
        poster = POSTERS + entry["poster"] if entry.get("poster") else None
        if entry.get("message_id"):
            if entry.get("photo"):
                edited = self.edit(entry["message_id"], {**common, **caption}, "Caption")
            elif poster:
                # Turns a text message, such as the list of titles found, into a photo.
                media = {"type": "photo", "media": poster, **caption}
                edited = self.edit(entry["message_id"], {**common, "media": media}, "Media")
                entry["photo"] = edited
            else:
                edited = self.edit(entry["message_id"], {**common, **text})
            if edited:
                return
        if poster:
            sent = self.telegram.call(
                "POST", "/sendPhoto", body={**common, "photo": poster, **caption}
            )
        else:
            sent = self.telegram.call("POST", "/sendMessage", body={**common, **text})
        entry.update(message_id=sent["result"]["message_id"], photo=bool(poster))

    def send(self, message):
        """For messages that aren't a request's. Returns the message's ID."""
        body = {"chat_id": self.owner, **message}
        return self.telegram.call("POST", "/sendMessage", body=body)["result"]["message_id"]

    def edit(self, message_id, message, part="Text"):
        """False if the message is gone, for example because the owner deleted it."""
        try:
            body = {"chat_id": self.owner, **message, "message_id": message_id}
            self.telegram.call("POST", f"/editMessage{part}", body=body)
        except ApiError as error:
            if error.status != 400:
                raise
            return "message is not modified" in error.detail
        return True

    def say(self, text, markup=KEYBOARD):
        """Plain text, which also brings the buttons back under the chat."""
        self.send({"text": text, "reply_markup": markup})

    def remove_buttons(self, message_id):
        body = {"chat_id": self.owner, "message_id": message_id,
                "reply_markup": {"inline_keyboard": []}}
        self.telegram.call("POST", "/editMessageReplyMarkup", body=body)
