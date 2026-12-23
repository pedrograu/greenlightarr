"""Release and air dates, as Seerr passes them on from TMDB."""

from datetime import date

from .clock import today

# TMDB's types of film release, which Seerr passes on.
LIMITED_CINEMAS, CINEMAS, DIGITAL = 2, 3, 4


def season_name(season):
    return f"Season {season}" if season else "Specials"


def read_date(text):
    """TMDB gives a day, with or without a time. None if it's missing or malformed."""
    try:
        return date.fromisoformat((text or "")[:10])
    except ValueError:
        return None


def since(day):
    """Says whether the day has come: "since 14 May 2024" or "from 20 January 2030"."""
    return f"{'since' if day <= today() else 'from'} {day.day} {day:%B %Y}"


def day_name(day):
    return f"{day.day} {day:%B}" + (f" {day.year}" if day.year != today().year else "")


def film_days(details):
    """The first digital and cinema days in any country, or None for each one not known."""
    found = [
        (release.get("type"), read_date(release.get("release_date")))
        for country in (details.get("releases") or {}).get("results") or []
        for release in country.get("release_dates") or []
    ]
    digital = [day for kind, day in found if day and kind == DIGITAL]
    cinemas = [day for kind, day in found if day and kind in (LIMITED_CINEMAS, CINEMAS)]
    return min(digital, default=None), min(cinemas, default=None)


def film_dates(details):
    """Good releases tend to appear with the digital one."""
    digital, cinemas = film_days(details)
    if digital and digital > today():
        return f"🔜 <b>Not out yet: on digital {since(digital)}</b>"
    if digital:
        return f"📅 On digital {since(digital)}"
    text = "📅 No digital date known"
    return f"{text} · in cinemas {since(cinemas)}" if cinemas else text


def show_dates(details, seasons):
    """TMDB has no digital dates for shows. With many seasons, the first and last are enough."""
    days = {s.get("seasonNumber"): read_date(s.get("airDate")) for s in details.get("seasons") or []}
    seasons = [s for s in seasons if s] or seasons  # specials only matter on their own
    return "\n".join(
        f"📅 {season_name(s)}: " + (f"on air {since(days[s])}" if days.get(s) else "no air date known")
        for s in sorted({*seasons[:1], *seasons[-1:]})
    )


def has_ended(details):
    return details.get("status") in ("Ended", "Canceled")


def episode_names(episodes):
    """Such as "Season 2 E03, E04", from (day, season, number) of each episode."""
    seasons = {}
    for _, season, number in sorted(episodes, key=lambda e: e[1:]):
        seasons.setdefault(season, []).append(f"E{number:02}")
    return "; ".join(
        f"{season_name(s)} " + (", ".join(e) if len(e) <= 5 else f"{e[0]} to {e[-1]}")
        for s, e in seasons.items()
    )
