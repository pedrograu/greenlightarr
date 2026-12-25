"""Which of the releases found are usable, and how each one is described."""

import html

from .chat import fits_caption, short


def gigabytes(size):
    return f"{size / 1e9:.1f} GB"


def quality_name(release):
    return ((release.get("quality") or {}).get("quality") or {}).get("name") or "Unknown quality"


def covers(release):
    """What part of a show a release holds. Empty for a film."""
    seasons = release.get("seasonNumbers") or []
    if len(seasons) > 1:
        return f"Seasons {min(seasons)}-{max(seasons)}"
    if release.get("fullSeason"):
        return "Full season"
    episodes = release.get("mappedEpisodeNumbers") or release.get("episodeNumbers") or []
    return "+".join(f"E{number:02}" for number in episodes)


def describe(number, release, length=150):
    languages = ", ".join(l["name"] for l in release.get("languages") or []) or "Unknown language"
    languages = short(languages, 40)
    facts = [quality_name(release), languages, gigabytes(release.get("size") or 0)]
    if covers(release):
        facts.insert(0, covers(release))
    if release.get("seeders") is not None:
        facts.append(f"{release['seeders']} seeders")
    lines = [f"{star(number, release)}<b>{number}.</b> {html.escape(' · '.join(facts))}"]
    lines.append(f"<i>{html.escape(short(release.get('title') or '', length))}</i>")
    if release.get("sent"):
        lines.append("⬇️ Downloading")
    elif release.get("on_disk"):
        lines.append("✅ Downloaded")
    elif release.get("rejected"):
        lines.append(f"⚠️ {html.escape(short(warning(release), min(length, 120)))}")
    return "\n".join(lines)


def warning(release):
    """Having another version matters least, and Radarr and Sonarr take a long sentence to say it."""
    reasons = release.get("rejections") or ["outside your rules"]
    others = [reason for reason in reasons if not reason.startswith("Existing file")]
    return others[0] if others else "Have another version"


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


def describe_page(title, page):
    """Long names are cut only as much as it takes to fit under the poster."""
    for length in (150, 120, 90, 60, 40, 20):
        text = "\n\n".join([title, *(describe(i + 1, r, length) for i, r in page)])
        if fits_caption(text):
            break
    return text


def star(number, release):
    """Radarr and Sonarr rank their best release first, and the lists keep that order."""
    return "⭐ " if number == 1 and not release.get("rejected") else ""


def button_label(number, release):
    facts = [str(number), covers(release), quality_name(release), gigabytes(release.get("size") or 0)]
    mark = "⚠️ " if release.get("rejected") else star(number, release)
    return mark + " · ".join(filter(None, facts))


def usable_for_film(releases, movie_id):
    """Only releases Radarr matched to this film, the ones inside its rules first, in its order."""
    matched = [
        r for r in releases
        if r.get("downloadAllowed") and r.get("mappedMovieId") in (None, movie_id)
    ]
    return sorted(matched, key=lambda r: bool(r.get("rejected")))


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
            bool(r.get("rejected")),
            not r.get("fullSeason"),
            r.get("mappedEpisodeNumbers") or r.get("episodeNumbers") or [],
        ),
    )
