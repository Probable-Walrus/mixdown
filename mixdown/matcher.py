import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

from mixdown.errors import SourceError

DOUBTFUL_BELOW = 70
TITLE_POINTS = 40
ARTIST_POINTS = 25
LENGTH_POINTS = 35
OTHER_VERSION_PENALTY = 40
MAX_TEXT = 300  # longer than any real title; keeps hostile ones from slowing the patterns below

OTHER_VERSION = re.compile(
    r"\b(live|cover|remix|karaoke|instrumental|nightcore|slowed|sped up|reverb|8d|reaction|tutorial)\b"
)
TITLE_EXTRAS = re.compile(
    r"\s*-\s*[^-]*remaster[^-]*$|\s*[(\[](feat|ft|with)\b[^)\]]*[)\]]",
    re.IGNORECASE,
)
PUNCTUATION = re.compile(r"[^\w\s]")


@dataclass(frozen=True)
class Candidate:
    url: str
    title: str
    channel: str
    seconds: int


@dataclass(frozen=True)
class Match:
    url: str
    score: int
    doubtful: bool


def _normalize(text):
    text = unicodedata.normalize("NFKC", text[:MAX_TEXT]).casefold()
    return " ".join(PUNCTUATION.sub("", text).split())


def _song_title(track):
    return TITLE_EXTRAS.sub("", track.title[:MAX_TEXT]).strip()


def _first_artist(track):
    return track.artist[:MAX_TEXT].split(",")[0].strip()


def search_query(track):
    return f"{_first_artist(track)} {_song_title(track)}"


def _title_share(track, candidate):
    wanted = _normalize(_song_title(track))
    found = _normalize(candidate.title)
    if not wanted:
        return 0
    if wanted in found:
        return 1
    return SequenceMatcher(None, wanted, found).ratio()


def _artist_share(track, candidate):
    artist = _normalize(_first_artist(track))
    where = _normalize(f"{candidate.title} {candidate.channel}")
    return 1 if artist and artist in where else 0


def _length_share(track, candidate):
    if not track.seconds or not candidate.seconds:
        return 0.5
    difference = abs(track.seconds - candidate.seconds)
    if difference <= 3:
        return 1
    if difference <= 10:
        return 0.8
    if difference <= 30:
        return 0.3
    return 0


def _penalty(track, candidate):
    wanted = set(OTHER_VERSION.findall(_normalize(track.title)))
    found = set(OTHER_VERSION.findall(_normalize(candidate.title)))
    return OTHER_VERSION_PENALTY if found - wanted else 0


def _score(track, candidate):
    points = (
        TITLE_POINTS * _title_share(track, candidate)
        + ARTIST_POINTS * _artist_share(track, candidate)
        + LENGTH_POINTS * _length_share(track, candidate)
        - _penalty(track, candidate)
    )
    return round(points)


def _is_own_channel(track, candidate):
    artist = _normalize(_first_artist(track))
    return bool(artist) and artist in _normalize(candidate.channel)


def best_match(track, candidates):
    if not candidates:
        raise SourceError("No match found on YouTube")
    best = max(candidates, key=lambda c: (_score(track, c), _is_own_channel(track, c)))
    score = _score(track, best)
    return Match(url=best.url, score=score, doubtful=score < DOUBTFUL_BELOW)
