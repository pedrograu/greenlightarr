"""Which of the releases found are usable, and how each one is described."""

import re

from .chat import short

# Reasons that only say a file is there already, which the lists show by themselves.
HAVE_FILE = ("Existing file", "Episode file on disk", "Has same ")


def gigabytes(size):
    return f"{size / 1e9:.1f} GB"


def quality_name(release):
    """Such as "1080p WEB". A show's episode takes the place of where its quality comes from."""
    name = ((release.get("quality") or {}).get("quality") or {}).get("name") or "Unknown quality"
    parts = re.fullmatch(r"([\w ]+)-(\d+p)( Remux)?", name)
    if not parts:
        return name
    source, resolution, remux = parts.groups("")
    if covers(release):
        return resolution
    return f"{resolution} {source.replace('WEBDL', 'WEB')}{remux}"


def language_names(release):
    names = [language["name"] for language in release.get("languages") or []]
    more = f" +{len(names) - 2}" if len(names) > 2 else ""
    return short(", ".join(names[:2]), 30) + more or "Unknown language"


def covers(release):
    """What part of a show a release holds. Empty for a film."""
    seasons = release.get("seasonNumbers") or []
    if len(seasons) > 1:
        return f"Seasons {min(seasons)}-{max(seasons)}"
    if release.get("fullSeason"):
        return "Full season"
    return "+".join(f"E{number:02}" for number in episode_numbers(release))


def warning(release):
    """The reason that matters most of why a release is outside the rules, if there is one."""
    if not release.get("rejected"):
        return ""
    reasons = release.get("rejections") or ["Outside your rules"]
    return next((reason for reason in reasons if not reason.startswith(HAVE_FILE)), "")


def on_disk(history, episodes):
    """The guids of the releases that the files on disk came from.

    Quality and size can't tell two releases apart, but Sonarr's history can: it links each file
    to its download, and each download to the release that was sent. A season pack counts while
    every episode it brought is still the one on disk.
    """
    sent = {
        event["downloadId"]: event["data"].get("guid")
        for event in history if event["eventType"] == "grabbed" and event.get("downloadId")
    }
    files = {episode["id"]: str(episode["episodeFileId"]) for episode in episodes if episode["hasFile"]}
    brought, kept = {}, {}
    for event in history:
        guid = sent.get(event.get("downloadId"))
        if guid and event["eventType"] == "downloadFolderImported":
            episode = event["episodeId"]
            brought.setdefault(guid, set()).add(episode)
            if event["data"].get("fileId") == files.get(episode, ""):
                kept.setdefault(guid, set()).add(episode)
    return {guid for guid in kept if kept[guid] == brought[guid]}


def episode_numbers(release):
    """Empty for a whole season, or if the name doesn't say."""
    if release.get("fullSeason") or len(release.get("seasonNumbers") or []) > 1:
        return []
    return release.get("mappedEpisodeNumbers") or release.get("episodeNumbers") or []


def facts(release):
    size = gigabytes(release.get("size") or 0)
    return " · ".join(filter(None, [covers(release), quality_name(release), size]))


def button_label(release, best=False):
    """Radarr and Sonarr rank their best release first, and the lists keep that order."""
    mark = "⚠️ " if warning(release) else "⭐ " if best else ""
    return f"{mark}{facts(release)} · {language_names(release)}"


def warnings(releases):
    """A line for each reason, naming its releases unless all share it."""
    reasons = {}
    for release in releases:
        reasons.setdefault(short(warning(release), 60), []).append(facts(release))
    if len(reasons) == 1:
        return [f"⚠️ {reason}" for reason in reasons if reason]
    return [
        f"⚠️ {short('; '.join(names), 60)}: {reason}" for reason, names in reasons.items() if reason
    ]


def usable_for_film(releases, movie_id):
    """Only releases Radarr matched to this film, the ones inside its rules first, in its order."""
    matched = [
        r for r in releases
        if r.get("downloadAllowed") and r.get("mappedMovieId") in (None, movie_id)
    ]
    return sorted(matched, key=lambda r: bool(warning(r)))


def usable_for_season(releases, series_id, season):
    """Like films, with whole seasons before single episodes."""
    matched = [
        r for r in releases
        if r.get("downloadAllowed")
        and r.get("mappedSeriesId") in (None, series_id)
        and (r.get("mappedSeasonNumber") in (None, season) or season in (r.get("seasonNumbers") or []))
    ]
    return sorted(
        matched,
        key=lambda r: (
            bool(warning(r)),
            not r.get("fullSeason"),
            r.get("mappedEpisodeNumbers") or r.get("episodeNumbers") or [],
        ),
    )
