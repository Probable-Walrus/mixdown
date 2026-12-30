import os
import re
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from mixdown.errors import Blocked, SourceError
from mixdown.http import HttpError, get_bytes, is_picture_address
from mixdown.matcher import Candidate, best_match, search_query
from mixdown.models import Collection, Track
from mixdown.programs import find_program
from mixdown.tags import write_cover, write_tags
from mixdown.updates import GATE

MAX_TRACKS = 500
MAX_HOURS = 4
MAX_BYTES = 2 * 1024 ** 3
LIVE_NOW = {"is_live", "is_upcoming"}
SEARCH_RESULTS = 5
LOCK_ATTEMPTS = 10
LOCK_WAIT_SECONDS = 0.5
SECONDS_BETWEEN_DOWNLOADS = (5, 10)  # yt-dlp's recommended pacing for YouTube
DOWNLOAD_SHARE = 90  # conversion takes the rest of the progress bar

BLOCK_SIGNS = ("not a bot", "sign in to confirm", "http error 429", "rate-limit")
BLOCKED_MESSAGE = "YouTube is blocking requests from this connection. Try again later."
AGE_SIGN = "confirm your age"
AGE_MESSAGE = "YouTube only gives this video to signed-in adults"
UNAVAILABLE_TITLES = {"[Deleted video]", "[Private video]", "[Unavailable]"}
UNKNOWN_ARTIST = "Unknown artist"
DEFAULT_PLAYLIST_TITLE = "YouTube playlist"
TITLE_NOISE = re.compile(
    r"\s*[(\[][^)\]]*(official|lyrics?|audio|music video|visuali[sz]er)[^)\]]*[)\]]",
    re.IGNORECASE,
)
ERROR_PREFIX = re.compile(r"^ERROR:\s*(\[[^\]]+\]\s*[\w-]+:\s*)?")


def explain(text):
    if AGE_SIGN in text.lower():
        return SourceError(AGE_MESSAGE)
    if any(sign in text.lower() for sign in BLOCK_SIGNS):
        return Blocked(BLOCKED_MESSAGE)
    first_line = text.split("\n", 1)[0]
    reason = ERROR_PREFIX.sub("", first_line).split(". ")[0].rstrip(".").strip()
    return SourceError(reason or "Download failed")


def name_song(info):
    artists = info.get("artists") or [None]
    artist = info.get("artist") or artists[0]
    if info.get("track") and artist:
        return info["track"], artist

    title = TITLE_NOISE.sub("", info["title"]).strip() or info["title"]
    if " - " in title:
        artist, song = title.split(" - ", 1)
        return song.strip(), artist.strip()

    channel = info.get("channel") or info.get("uploader") or UNKNOWN_ARTIST
    return title, channel.removesuffix(" - Topic")


def percent_done(update):
    if update["status"] == "finished":
        return DOWNLOAD_SHARE
    total = update.get("total_bytes") or update.get("total_bytes_estimate")
    downloaded = update.get("downloaded_bytes")
    if not total or downloaded is None:
        return None
    return min(int(downloaded / total * DOWNLOAD_SHARE), DOWNLOAD_SHARE)


def deno_path():
    beside_python = str(Path(sys.executable).parent)
    return find_program("deno", [beside_python]) or find_program("deno")


def _base_options():
    deno = deno_path()
    ffmpeg = find_program("ffmpeg")
    options = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "js_runtimes": {"deno": {"path": deno}} if deno else {},  # yt-dlp's own search includes the start folder
    }
    if ffmpeg:
        options["ffmpeg_location"] = str(Path(ffmpeg).parent)
    return options


recover = None  # set by the mixdown command: what to do when an updated yt-dlp can't be loaded


def _with_yt_dlp(action):
    """Loaded on first use, so a newer yt-dlp can replace it while Mixdown runs."""
    try:
        with GATE.using():
            import yt_dlp
            return action(yt_dlp)
    except ImportError:
        if recover is None:
            raise
        recover()
        with GATE.using():
            import yt_dlp
            return action(yt_dlp)


def _is_download_error(error):
    kinds = type(error).__mro__
    return any(kind.__name__ == "DownloadError" and kind.__module__.startswith("yt_dlp") for kind in kinds)


@contextmanager
def _explained():
    try:
        yield
    except Exception as error:
        if _is_download_error(error):
            raise explain(str(error)) from error
        raise


def _extract(url):
    options = _base_options() | {"extract_flat": "in_playlist", "playlistend": MAX_TRACKS}

    def extract(yt_dlp):
        with yt_dlp.YoutubeDL(options) as ydl:
            return ydl.extract_info(url, download=False)

    return _with_yt_dlp(extract)


def _download(url, options):
    def download(yt_dlp):
        with yt_dlp.YoutubeDL(options) as ydl:
            ydl.download([url])

    _with_yt_dlp(download)


def _make_track(info, number):
    title, artist = name_song(info)
    return Track(
        number=number,
        title=title,
        artist=artist,
        seconds=int(info.get("duration") or 0),
        url=f"https://www.youtube.com/watch?v={info['id']}",
    )


def _is_live(info):
    return bool(info.get("is_live")) or info.get("live_status") in LIVE_NOW


def why_refused(info):
    if _is_live(info):
        return "Live streams can't be converted"
    if (info.get("duration") or 0) > MAX_HOURS * 60 * 60:
        return f"Videos longer than {MAX_HOURS} hours can't be converted"
    return None


def _is_usable(entry):
    return bool(
        entry
        and entry.get("id")
        and entry.get("title")
        and entry["title"] not in UNAVAILABLE_TITLES
        and not _is_live(entry)
    )


def _largest_thumbnail(info):
    thumbnails = info.get("thumbnails") or [{}]
    return info.get("thumbnail") or thumbnails[-1].get("url", "")


def _thumbnail(entry):
    return _largest_thumbnail(entry) or f"https://i.ytimg.com/vi/{entry['id']}/hqdefault.jpg"


def _search_entries(query, count, extract):
    with _explained():
        info = extract(f"ytsearch{count}:{query}")
    return [e for e in (info or {}).get("entries") or [] if _is_usable(e)]


class YouTubeSearch:
    def __init__(self, extract=_extract):
        self.extract = extract

    def search(self, query, limit):
        found = _search_entries(query, limit, self.extract)
        entries = [entry for entry in found if entry.get("duration")]
        tracks = [_make_track(entry, 1) for entry in entries]
        return [replace(track, key=track.url, thumbnail=_thumbnail(entry)) for track, entry in zip(tracks, entries)]


def search_youtube(track, extract=_extract):
    found = _search_entries(search_query(track), SEARCH_RESULTS, extract)
    entries = [entry for entry in found if entry.get("duration")]  # a stream that never ends has no length
    return [
        Candidate(
            url=f"https://www.youtube.com/watch?v={e['id']}",
            title=e["title"],
            channel=e.get("channel") or e.get("uploader") or "",
            seconds=int(e.get("duration") or 0),
        )
        for e in entries
    ]


class YouTubeSource:
    def __init__(self, extract=_extract):
        self.extract = extract

    def resolve(self, link):
        with _explained():
            info = self.extract(link.url)
        if not info:
            raise SourceError("YouTube returned no details for this link")
        if link.kind == "track":
            return self._video(info)
        return self._playlist(info)

    def _video(self, info):
        if _is_live(info):
            raise SourceError("Live streams can't be converted")
        if not _is_usable(info):
            raise SourceError("This video isn't available")
        track = _make_track(info, 1)
        return Collection(
            title=track.title,
            kind="track",
            source="youtube",
            tracks=[track],
            cover=_largest_thumbnail(info),
        )

    def _playlist(self, info):
        entries = [e for e in info.get("entries") or [] if _is_usable(e)]
        if not entries:
            raise SourceError("This playlist has no videos that can be downloaded")
        total = info.get("playlist_count") or 0
        notice = f"Only the first {MAX_TRACKS} of {total} videos can be downloaded at once." if total > MAX_TRACKS else ""
        return Collection(
            title=info.get("title") or DEFAULT_PLAYLIST_TITLE,
            kind="playlist",
            source="youtube",
            tracks=[_make_track(e, i) for i, e in enumerate(entries, start=1)],
            cover=_largest_thumbnail(info),
            notice=notice,
        )


def _move_into_place(source, target):
    for attempt in range(1, LOCK_ATTEMPTS + 1):
        try:
            return os.replace(source, target)
        except PermissionError:  # on Windows, antivirus often holds new files briefly
            if attempt == LOCK_ATTEMPTS:
                raise
            time.sleep(LOCK_WAIT_SECONDS)


class YouTubeAudio:
    def __init__(self, download=_download, extract=_extract, fetch_cover=get_bytes):
        self.download = download
        self.extract = extract
        self.fetch_cover = fetch_cover

    def fetch(self, track, path, on_progress):
        match = None
        url = track.url
        if not url:
            match = best_match(track, search_youtube(track, self.extract))
            url = match.url

        def report(update):
            percent = percent_done(update)
            if percent is not None:
                on_progress(percent)

        refusals = []
        with tempfile.TemporaryDirectory(dir=path.parent, ignore_cleanup_errors=True) as folder:
            with _explained():
                self.download(url, _download_options(folder, report, refusals))
            if refusals:
                raise SourceError(refusals[0])
            audio = Path(folder) / "audio.mp3"
            if not audio.exists():
                raise SourceError("No audio came back for this video")
            write_tags(audio, track)
            self._add_cover(audio, track)
            _move_into_place(audio, path)
        return match

    def _add_cover(self, audio, track):
        if not is_picture_address(track.cover):
            return
        try:
            write_cover(audio, self.fetch_cover(track.cover))
        except (OSError, HttpError):
            pass  # the video thumbnail stays as the cover


def _download_options(folder, report, refusals=None):
    shortest, longest = SECONDS_BETWEEN_DOWNLOADS

    def check(info, *, incomplete=False):
        reason = why_refused(info)
        if reason and refusals is not None:
            refusals.append(reason)
        return reason  # yt-dlp skips the video when it gets a reason

    return _base_options() | {
        "format": "bestaudio/best",
        "match_filter": check,
        "max_filesize": MAX_BYTES,
        "outtmpl": folder.replace("%", "%%") + "/audio.%(ext)s",
        "progress_hooks": [report],
        "sleep_interval": shortest,
        "max_sleep_interval": longest,
        "writethumbnail": True,
        "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "0"},
            {"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"},
            {"key": "EmbedThumbnail"},
        ],
    }
