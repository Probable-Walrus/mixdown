import json
import logging
import re

from mixdown.errors import SourceError
from mixdown.http import HttpError, get_text
from mixdown.models import Collection, Track

log = logging.getLogger("mixdown")

EMBED_LIMIT = 100
TRACK_ADDRESS = re.compile(r"spotify:track:([A-Za-z0-9]{22})")
TRACK_URL = "https://open.spotify.com/track/{}"
PAGE_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL)
SONG_COUNT = re.compile(r'name="music:song_count" content="(\d+)"')

CHANGED_PAGE = "Spotify's page has changed, so this link can't be read right now"
NOT_FOUND = "Spotify can't show this link. It may be private."
UNREACHABLE = "Spotify couldn't be reached"


def _read_entity(html):
    found = PAGE_DATA.search(html)
    if not found:
        raise SourceError(CHANGED_PAGE)
    try:
        page = json.loads(found.group(1))["props"]["pageProps"]
    except (ValueError, KeyError, TypeError) as error:
        raise SourceError(CHANGED_PAGE) from error
    if page.get("status") == 404:
        raise SourceError(NOT_FOUND)
    try:
        return page["state"]["data"]["entity"]
    except (KeyError, TypeError) as error:
        raise SourceError(CHANGED_PAGE) from error


def _largest_image(entity):
    sources = (entity.get("coverArt") or {}).get("sources")
    if sources:
        return sources[0]["url"]
    images = (entity.get("visualIdentity") or {}).get("image")
    if images:
        return max(images, key=lambda image: image.get("maxWidth") or 0)["url"]
    return ""


def _track_page(row):
    found = TRACK_ADDRESS.fullmatch(row.get("uri") or "")
    return TRACK_URL.format(found.group(1)) if found else ""


def _single_track(entity, cover, link):
    artists = ", ".join(artist["name"] for artist in entity.get("artists") or [])
    return Track(
        number=1,
        title=entity.get("title") or entity["name"],
        artist=artists or entity.get("subtitle", ""),
        seconds=entity.get("duration", 0) // 1000,
        cover=cover,
        key=link.url,
    )


def _listed_tracks(entity, album, cover):
    rows = [row for row in entity.get("trackList") or [] if row.get("title")]
    return [
        Track(
            number=number,
            title=row["title"],
            artist=row.get("subtitle", ""),
            seconds=(row.get("duration") or 0) // 1000,
            album=album,
            cover=cover,
            key=_track_page(row),
        )
        for number, row in enumerate(rows, start=1)
    ]


def parse_embed(html, link):
    entity = _read_entity(html)
    title = entity.get("title") or entity.get("name") or "Spotify"
    cover = _largest_image(entity)
    if link.kind == "track":
        tracks = [_single_track(entity, cover, link)]
    elif link.kind == "album":
        tracks = _listed_tracks(entity, title, cover)
    else:
        tracks = _listed_tracks(entity, "", "")
    if not tracks:
        raise SourceError("This link has no tracks that can be downloaded")
    return Collection(title=title, kind=link.kind, source="spotify", tracks=tracks, cover=cover)


def parse_song_count(html):
    found = SONG_COUNT.search(html)
    return int(found.group(1)) if found else None


class SpotifySource:
    def __init__(self, fetch=get_text):
        self.fetch = fetch

    def resolve(self, link):
        try:
            html = self.fetch(f"https://open.spotify.com/embed/{link.kind}/{link.id}")
        except (OSError, HttpError) as error:
            log.warning("Reading %s failed: %s", link.url, error)
            raise SourceError(UNREACHABLE) from error
        collection = parse_embed(html, link)
        if link.kind == "playlist" and len(collection.tracks) == EMBED_LIMIT:
            return self._with_shortfall_notice(collection, link)
        return collection

    def _with_shortfall_notice(self, collection, link):
        total = self._real_size(link)
        if total == EMBED_LIMIT:
            return collection
        shown = f"first {EMBED_LIMIT} of {total} tracks" if total else f"first {EMBED_LIMIT} tracks, and there may be more"
        notice = f"Spotify only shows the {shown}."
        return Collection(
            title=collection.title,
            kind=collection.kind,
            source=collection.source,
            tracks=collection.tracks,
            cover=collection.cover,
            notice=notice,
        )

    def _real_size(self, link):
        try:
            return parse_song_count(self.fetch(link.url))
        except (OSError, HttpError):
            return None
