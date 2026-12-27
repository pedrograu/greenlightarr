"""Which of the releases found are usable, and how each one is described."""

import html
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


def downloaded(history, episodes):
    """The guids of the releases that already brought files, even if later ones replaced them.

    Sonarr's history links each import to its download, and each download to the release sent.
    One counts while every episode it brought has a file, whichever release that came from.
    """
    sent, brought = {}, {}
    for event in history:
        if event["eventType"] == "grabbed" and event.get("downloadId"):
            sent.setdefault(event["downloadId"], set()).add(event["data"].get("guid"))
    for event in history:
        if event["eventType"] == "downloadFolderImported":
            for guid in sent.get(event.get("downloadId"), ()):
                brought.setdefault(guid, set()).add(event["episodeId"])
    files = {episode["id"] for episode in episodes if episode.get("hasFile")}
    return {guid for guid, some in brought.items() if some <= files}


def episode_numbers(release):
    """Empty for a whole season, or if the name doesn't say."""
    if release.get("fullSeason") or len(release.get("seasonNumbers") or []) > 1:
        return []
    return release.get("mappedEpisodeNumbers") or release.get("episodeNumbers") or []


def facts(release):
    size = gigabytes(release.get("size") or 0)
    return " · ".join(filter(None, [covers(release), quality_name(release), size]))


def is_best(number, release):
    """Radarr and Sonarr rank their best release first, and the lists keep that order."""
    return number == 1 and not warning(release)


def button_label(number, release, stars=False):
    mark = "⚠️ " if warning(release) else "⭐ " if stars and is_best(number, release) else ""
    return f"{mark}{number} · {facts(release)}"


def tracker_name(release):
    """Without what tools add at the end, as in "Some Tracker (API) (Prowlarr)"."""
    name = release.get("indexer") or ""
    return short(re.sub(r"(\s*\([^()]*\))+\s*$", "", name) or name, 40)


def page_link(release):
    """The release's page on its tracker, or None.

    The other addresses can carry the owner's personal key, so nothing equal to them will do.
    """
    link = release.get("infoUrl") or ""
    if link in (release.get("guid"), release.get("downloadUrl")):
        return None
    return link if re.fullmatch(r"https?://[^\s/]\S*", link, re.IGNORECASE) else None


def describe(number, release, name, best=False):
    about = " · ".join(filter(None, [
        facts(release), language_names(release), tracker_name(release)
    ]))
    lines = [f"<b>{'⭐ ' if best else ''}{number}.</b> {html.escape(about)}"]
    link = page_link(release)
    if name and link:
        lines.append(f'<a href="{html.escape(link)}">{html.escape(name)}</a>')
    elif name:
        lines.append(f"<i>{html.escape(name)}</i>")
    if warning(release):
        lines.append(f"⚠️ {html.escape(short(warning(release), 60))}")
    return "\n".join(lines)


# What the names of a list have in common: the title, then the episode or the film's year.
REPEATED = [
    re.compile(rf".*?\b({which})\b\W*(?=\w)", re.IGNORECASE)
    for which in (r"S\d+([ .-]?E\d+)*|\d{1,2}x\d{2,3}", r"(19|20)\d\d")
]


def own_parts(names):
    """Each name without what it repeats, or whole if another would then look the same."""
    parts = []
    for name in names:
        start = next(filter(None, (pattern.match(name) for pattern in REPEATED)), None)
        parts.append(f"…{name[start.end():]}" if start else name)
    return [part if parts.count(part) == 1 else name for name, part in zip(names, parts)]


def describe_page(heading, numbered, fits, stars=False):
    """The text for the first releases of (number, release), and how many of them it holds.

    The names are what tells releases apart. So if they don't all fit, there are fewer, then they
    lose what they repeat, and only a name that doesn't fit by itself loses its end.
    """
    def text(names):
        releases = [
            describe(*each, name, best=stars and is_best(*each))
            for each, name in zip(numbered, names)
        ]
        return "\n\n".join([heading, *releases])

    full = [release.get("title") or "" for _, release in numbered]
    own = own_parts(full)
    most = len(numbered)
    choices = [full[:count] for count in range(most, min(3, most) - 1, -1)]
    choices += [own[:count] for count in range(most, 0, -1)]
    choices += [[short(own[0], length)] for length in range(len(own[0]) - 1, 0, -1)]
    names = next((names for names in choices if fits(text(names))), choices[-1])
    return text(names), len(names)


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
