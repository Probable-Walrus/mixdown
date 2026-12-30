import threading
import time

import pytest

from mixdown.errors import SourceError
from mixdown.jobs import JobRunner
from mixdown.links import Link
from mixdown.models import Collection, Track
from mixdown.youtube import YouTubeAudio, YouTubeSource, _download_options, search_youtube

SONG = {"id": "aaaaaaaaaaa", "title": "The Marrow Kites - Salt Road", "duration": 222}
STREAM = {"id": "livelivelive", "title": "lofi beats to study to 24/7", "live_status": "is_live", "duration": None}
PREMIERE = {"id": "soonsoonsoo", "title": "Premiere tonight", "live_status": "is_upcoming"}
TRACK = Track(number=1, title="Salt Road", artist="The Marrow Kites", seconds=222, url="https://www.youtube.com/watch?v=x")


def titles(collection):
    return [track.title for track in collection.tracks]


def test_playlist_skips_live():
    info = {"title": "Road Mix", "entries": [SONG, STREAM, PREMIERE]}
    playlist = YouTubeSource(extract=lambda url: info).resolve(Link("youtube", "playlist", "PLabc"))
    assert titles(playlist) == ["Salt Road"]


def test_match_skips_live():
    found = search_youtube(TRACK, extract=lambda query: {"entries": [STREAM, SONG]})
    assert [candidate.url for candidate in found] == ["https://www.youtube.com/watch?v=aaaaaaaaaaa"]


def test_match_skips_unknown_length():
    endless = SONG | {"id": "bbbbbbbbbbb", "duration": None}
    assert search_youtube(TRACK, extract=lambda query: {"entries": [endless]}) == []


class TestRefused:
    def refusal(self, details):
        check = _download_options("folder", lambda update: None)["match_filter"]
        return check(details, incomplete=False)

    def test_normal_video_ok(self):
        assert self.refusal({"duration": 222, "is_live": False}) is None

    def test_live(self):
        assert "Live" in self.refusal({"is_live": True})
        assert "Live" in self.refusal({"live_status": "is_live"})

    def test_too_long(self):
        assert "4 hours" in self.refusal({"duration": 4 * 60 * 60 + 1})
        assert self.refusal({"duration": 4 * 60 * 60}) is None

    def test_too_big(self):
        assert _download_options("folder", lambda update: None)["max_filesize"] == 2 * 1024 ** 3


def test_refusal_reason_shown(tmp_path):
    def download(url, options):
        options["match_filter"]({"is_live": True}, incomplete=False)  # yt-dlp then skips the video

    with pytest.raises(SourceError, match="Live streams can't be converted"):
        YouTubeAudio(download=download).fetch(TRACK, tmp_path / "song.mp3", lambda percent: None)


class EndlessAudio:
    def __init__(self):
        self.started = threading.Event()
        self.stopped = threading.Event()
        self.reports = 0

    def fetch(self, track, path, on_progress):
        self.started.set()
        try:
            for _ in range(300):
                time.sleep(0.01)
                self.reports += 1
                on_progress(10)
        finally:
            self.stopped.set()
        path.write_bytes(b"three seconds of download")


@pytest.fixture
def endless(tmp_path):
    audio = EndlessAudio()
    runner = JobRunner(audio, tmp_path)
    job = runner.create(Collection(title="Stream", kind="track", source="youtube", tracks=[TRACK]))
    runner.start(job.id)
    assert audio.started.wait(timeout=5)
    return audio, runner, job


def test_remove_stops_download(endless):
    audio, runner, job = endless
    runner.remove(job.id)
    assert audio.stopped.wait(timeout=5)
    assert audio.reports < 300
    assert not list(job.folder.glob("*.mp3"))


def test_clear_stops_downloads(endless):
    audio, runner, job = endless
    runner.clear()
    assert audio.stopped.wait(timeout=5)
    assert audio.reports < 300


def test_stop_stops_downloads(endless):
    audio, runner, job = endless
    runner.stop()
    assert audio.stopped.wait(timeout=5)
    assert audio.reports < 300


def test_shutdown_stops_queue(tmp_path, fake_audio):
    from fastapi.testclient import TestClient

    from mixdown.config import Settings
    from mixdown.main import create_app

    app = create_app(Settings(demo=True, downloads=tmp_path), audio=fake_audio)
    with TestClient(app, base_url="http://mixdown.localhost:8000", headers={"Origin": "http://mixdown.localhost:8000"}) as client:
        assert client.get("/api/list").status_code == 200
    with pytest.raises(RuntimeError, match="shutdown"):
        app.state.runner.pool.submit(print)
