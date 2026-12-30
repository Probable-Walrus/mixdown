import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
SPOTIFY_HOST = "open.spotify.com"
SPOTIFY_KINDS = {"track", "album", "playlist"}

VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
PLAYLIST_ID = re.compile(r"[A-Za-z0-9_-]+")
SPOTIFY_ID = re.compile(r"[A-Za-z0-9]{22}")

LINK_START = re.compile(r"[a-z][a-z0-9+.-]*://|https?:|www\.|spotify:(track|album|playlist):", re.IGNORECASE)
BARE_ADDRESS = re.compile(r"(?:[a-z0-9-]+\.)+([a-z]{2,})(?:[/?#:]\S*)?", re.IGNORECASE)
ADDRESS_ENDINGS = {"com", "net", "org", "edu", "gov", "io", "tv", "fm", "be", "co", "uk", "de", "fr", "ly", "gg", "app", "xyz", "info"}


class InvalidLink(ValueError):
    pass


@dataclass(frozen=True)
class Link:
    source: str
    kind: str
    id: str

    @property
    def url(self):
        if self.source == "spotify":
            return f"https://{SPOTIFY_HOST}/{self.kind}/{self.id}"
        if self.kind == "playlist":
            return f"https://www.youtube.com/playlist?list={self.id}"
        return f"https://www.youtube.com/watch?v={self.id}"


def _is_address(word):
    if LINK_START.match(word):
        return True
    bare = BARE_ADDRESS.fullmatch(word)
    return bool(bare) and bare.group(1).lower() in ADDRESS_ENDINGS


def looks_like_link(text):
    return any(_is_address(word) for word in text.split())


def parse_link(text):
    if not text.strip():
        raise InvalidLink("Paste a link, or type a song to search")
    try:
        parts = urlsplit(text.strip())
    except ValueError:
        raise InvalidLink("That doesn't look like a link")
    if parts.scheme != "https" or parts.username:
        raise InvalidLink("Paste a full link starting with https://")

    segments = [s for s in parts.path.split("/") if s]
    query = parse_qs(parts.query)

    if parts.hostname == "youtu.be":
        link = _video(segments[0] if segments else "")
    elif parts.hostname in YOUTUBE_HOSTS:
        link = _youtube(segments, query)
    elif parts.hostname == SPOTIFY_HOST:
        link = _spotify(segments)
    else:
        raise InvalidLink("Only YouTube and Spotify links are supported")

    if link is None:
        raise InvalidLink("That link isn't a video, track, album or playlist")
    return link


def _youtube(segments, query):
    page = segments[0] if segments else ""
    if page == "watch":
        return _video(query.get("v", [""])[0])
    if page in {"shorts", "live"} and len(segments) == 2:
        return _video(segments[1])
    if page == "playlist":
        playlist_id = query.get("list", [""])[0]
        if PLAYLIST_ID.fullmatch(playlist_id):
            return Link("youtube", "playlist", playlist_id)
    return None


def _video(video_id):
    if VIDEO_ID.fullmatch(video_id):
        return Link("youtube", "track", video_id)
    return None


def _spotify(segments):
    if segments and segments[0].startswith("intl-"):
        segments = segments[1:]
    if len(segments) != 2:
        return None
    kind, spotify_id = segments
    if kind in SPOTIFY_KINDS and SPOTIFY_ID.fullmatch(spotify_id):
        return Link("spotify", kind, spotify_id)
    return None
