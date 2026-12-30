import functools
import shutil
import threading
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

from mixdown import http
from mixdown.models import Track
from mixdown.youtube import YouTubeAudio



@pytest.fixture
def plain_http_address(tmp_path):
    (tmp_path / "cover.jpg").write_bytes(b"served without encryption")
    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(tmp_path))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/cover.jpg"
    server.shutdown()


class TestHttpsOnly:
    def test_file_url_refused(self, tmp_path):
        secret = tmp_path / "secret.txt"
        secret.write_text("private")
        with pytest.raises(OSError):
            http.get_bytes(secret.as_uri())

    def test_plain_http_refused(self, plain_http_address):
        with pytest.raises(OSError):
            http.get_bytes(plain_http_address)

    @pytest.mark.parametrize("address", ["ftp://127.0.0.1/x", "data:text/plain,hello"])
    def test_other_schemes_refused(self, address):
        with pytest.raises(OSError):
            http.get_text(address)


class FakeAnswer:
    def __init__(self, size):
        self.size = size

    def __enter__(self):
        return self

    def __exit__(self, *problem):
        return False

    def read(self, amount=-1):
        return b"x" * (self.size if amount < 0 else min(self.size, amount))


class FakeOpener:
    def __init__(self, size):
        self.size = size

    def __call__(self):
        return self

    def open(self, request, timeout):
        return FakeAnswer(self.size)


class TestSizeLimit:
    def test_under_limit(self, monkeypatch):
        monkeypatch.setattr(http, "_opener", FakeOpener(http.MAX_BYTES))
        assert len(http.get_bytes("https://i.scdn.co/cover")) == http.MAX_BYTES

    def test_over_limit_refused(self, monkeypatch):
        monkeypatch.setattr(http, "_opener", FakeOpener(http.MAX_BYTES + 1))
        with pytest.raises(OSError, match="too large"):
            http.get_bytes("https://i.scdn.co/cover")


class TestOpener:
    def test_https_handler_only(self):
        kinds = {type(handler) for handler in http._opener().handlers}
        assert urllib.request.HTTPSHandler in kinds
        assert not kinds & {urllib.request.HTTPHandler, urllib.request.FileHandler, urllib.request.FTPHandler,
                            urllib.request.DataHandler}


class TestCovers:
    def fetched(self, cover, tiny_mp3, tmp_path):
        asked = []

        def download(url, options):
            shutil.copy(tiny_mp3, options["outtmpl"].replace("%%", "%").replace("%(ext)s", "mp3"))

        def fetch_cover(url):
            asked.append(url)
            raise OSError("not needed")

        track = Track(number=1, title="A", artist="B", seconds=1, url="https://www.youtube.com/watch?v=x", cover=cover)
        YouTubeAudio(download=download, fetch_cover=fetch_cover).fetch(track, tmp_path / "song.mp3", lambda p: None)
        return asked

    @pytest.mark.parametrize("cover", [
        "https://i.scdn.co/image/ab67616d",
        "https://image-cdn-fa.spotifycdn.com/image/ab67",
        "https://mosaic.scdn.co/640/ab67",
        "https://i.ytimg.com/vi/x/hq.jpg",
    ])
    def test_known_hosts_fetched(self, cover, tiny_mp3, tmp_path):
        assert self.fetched(cover, tiny_mp3, tmp_path) == [cover]

    @pytest.mark.parametrize("cover", [
        "https://evil.example/cover.jpg",
        "http://i.scdn.co/image/ab67616d",
        "https://i.scdn.co.evil.example/image",
        "https://evilscdn.co/image",
        "https://i.scdn.co@evil.example/image",
        "file:///C:/Users/me/secret.txt",
        "https://192.168.1.1/admin",
        "https://localhost/x",
    ])
    def test_other_hosts_skipped(self, cover, tiny_mp3, tmp_path):
        assert self.fetched(cover, tiny_mp3, tmp_path) == []
