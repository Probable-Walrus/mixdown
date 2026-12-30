import subprocess
import time

from mixdown.errors import Blocked, SourceError
from mixdown.matcher import Match
from mixdown.models import Collection, Track
from mixdown.programs import find_program

SONGS = [
    ("Salt Road", "The Marrow Kites", 222),
    ("Paper Lanterns", "Ivy Okafor", 245),
    ("Northbound", "Hollis Park", 198),
    ("Cold Coffee Sunday", "June Varga", 177),
    ("Glass Orchard", "The Marrow Kites", 311),
    ("Half a Mile Out", "Tomasz Reed", 216),
    ("Velvet Static", "Neon Parish", 262),
    ("Harbor Lights", "Ivy Okafor", 229),
]
TONE_SECONDS = 5


class DemoSource:
    def resolve(self, link):
        songs = SONGS[:1] if link.kind == "track" else SONGS
        tracks = [
            Track(number=i, title=title, artist=artist, seconds=seconds)
            for i, (title, artist, seconds) in enumerate(songs, start=1)
        ]
        title = tracks[0].title if link.kind == "track" else f"Demo {link.kind}"
        return Collection(title=title, kind=link.kind, source=link.source, tracks=tracks)


class DemoSearch:
    def search(self, query, limit):
        return [
            Track(number=1, title=title, artist=artist, seconds=seconds, key=f"demo:{title}")
            for title, artist, seconds in SONGS[:limit]
        ]


class DemoAudio:
    def __init__(self, step_seconds=0.4, fail_once=(), block_once=(), doubtful=()):
        self.doubtful = set(doubtful)
        self.step_seconds = step_seconds
        self.fail_once = set(fail_once)
        self.block_once = set(block_once)

    def fetch(self, track, path, on_progress):
        if track.number in self.block_once:
            self.block_once.discard(track.number)
            raise Blocked("YouTube is limiting requests for now.")
        if track.number in self.fail_once:
            self.fail_once.discard(track.number)
            raise SourceError("Video unavailable")
        for percent in (20, 40, 60, 80):
            time.sleep(self.step_seconds)
            on_progress(percent)
        ffmpeg = find_program("ffmpeg")
        if ffmpeg is None:
            raise SourceError("ffmpeg wasn't found")
        pitch = 220 + track.number * 40
        command = [
            ffmpeg, "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", f"sine=frequency={pitch}:duration={TONE_SECONDS}",
            "-q:a", "0", str(path),
        ]
        hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run(command, check=True, capture_output=True, creationflags=hidden)
        if track.number in self.doubtful:
            return Match(url="https://www.youtube.com/results?search_query=demo", score=40, doubtful=True)
        return None
