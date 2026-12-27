"""Release and air dates, as Seerr passes them on from TMDB."""

from datetime import date, datetime, timedelta

from . import clock

# TMDB's types of film release, which Seerr passes on.
LIMITED_CINEMAS, CINEMAS, DIGITAL = 2, 3, 4

AFTER_EPISODE = 2  # days from an episode to its reminder


def season_name(season):
    return f"Season {season}" if season else "Specials"


def read_date(text):
    """TMDB gives a day, with or without a time. None if it's missing or malformed."""
    try:
        return date.fromisoformat((text or "")[:10])
    except ValueError:
        return None


def day_name(day):
    return f"{day.day} {day:%B %Y}"


def has_aired(episode):
    """For an episode from Sonarr, which knows the hour. One without a date counts as not aired."""
    try:
        aired = datetime.fromisoformat(episode.get("airDateUtc") or "")
    except ValueError:
        return False
    return aired.timestamp() <= clock.now().timestamp()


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
    if digital:
        return f"📅 On digital: {day_name(digital)}"
    if cinemas:
        return f"📅 In cinemas: {day_name(cinemas)}\nNo digital date yet"
    return "📅 No release date yet"


def show_dates(details, seasons):
    """TMDB has no digital dates for shows. With many seasons, the first and last are enough."""
    days = {s.get("seasonNumber"): read_date(s.get("airDate")) for s in details.get("seasons") or []}
    following = details.get("nextEpisodeToAir") or {}
    current, day = following.get("seasonNumber"), read_date(following.get("airDate"))
    seasons = [s for s in seasons if s] or seasons  # specials only matter on their own
    lines = [
        f"📅 {season_name(s)}: " + (day_name(days[s]) if days.get(s) else "no air date yet")
        for s in sorted({*seasons[:1], *seasons[-1:]})
    ]
    if day and current in seasons:
        name = episode_names([(day, current, following["episodeNumber"])])
        lines.append(f"📅 Next: {name}, {day_name(day)}")
    return "\n".join(lines)


def next_dates(names, day):
    """When the next episodes air, and when the reminder comes."""
    return (f"📅 Next: {names}, {day_name(day)}\n"
            f"🔔 Reminder: {day_name(day + timedelta(days=AFTER_EPISODE))}")


def has_ended(details):
    return details.get("status") in ("Ended", "Canceled")


def episode_list(numbers):
    """Such as "E01, E02, E05-E09"."""
    runs = []
    for number in sorted(numbers):
        if runs and number == runs[-1][-1] + 1:
            runs[-1].append(number)
        else:
            runs.append([number])
    return ", ".join(
        f"E{run[0]:02}-E{run[-1]:02}" if len(run) > 2 else ", ".join(f"E{n:02}" for n in run)
        for run in runs
    )


def episode_names(episodes, only_season=False):
    """Such as "Season 2 E03, E04", from (day, season, number) of each episode."""
    seasons = {}
    for _, season, number in sorted(episodes, key=lambda e: e[1:]):
        seasons.setdefault(season, []).append(number)
    return "; ".join(
        episode_list(numbers) if only_season else f"{season_name(s)} {episode_list(numbers)}"
        for s, numbers in seasons.items()
    )
