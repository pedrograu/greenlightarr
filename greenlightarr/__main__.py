"""Reads the settings and starts the bot."""

import os
import re
import signal
import sys

from .api import Api
from .bot import Bot
from .store import Store

# Radarr and Sonarr can live under a path, such as http://server/radarr.
ADDRESS = r"https?://[\w.:-]+(/[\w./-]*)?"


def setting(name, pattern):
    value = os.environ.get(name, "").strip()
    if not re.fullmatch(pattern, value):
        sys.exit(f"The setting {name} is missing or malformed")
    return value


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    token = setting("TELEGRAM_BOT_TOKEN", r"\d+:[\w-]+")
    telegram_url = os.environ.get("TELEGRAM_URL", "https://api.telegram.org")
    key = r"[\w=+/-]+"
    Bot(
        telegram=Api("Telegram", f"{telegram_url}/bot{token}"),
        seerr=Api("Seerr", setting("SEERR_URL", ADDRESS),
                  {"X-Api-Key": setting("SEERR_API_KEY", key)}),
        radarr=Api("Radarr", setting("RADARR_URL", ADDRESS),
                   {"X-Api-Key": setting("RADARR_API_KEY", key)}),
        sonarr=Api("Sonarr", setting("SONARR_URL", ADDRESS),
                   {"X-Api-Key": setting("SONARR_API_KEY", key)}),
        owner=int(setting("TELEGRAM_OWNER_ID", r"\d+")),
        store=Store(os.environ.get("STATE_FILE", "/data/state.json")),
    ).run()


if __name__ == "__main__":
    main()
