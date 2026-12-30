import os
import socket
import webbrowser
from pathlib import Path

import pytest

from mixdown.errors import Blocked
from mixdown.models import Track

LOOPBACK = {"127.0.0.1", "::1", "localhost"}
QUIET_BROWSER = "cmd /c rem %s" if os.name == "nt" else "true %s"


class OutsideWorld(RuntimeError):
    def __init__(self, host):
        super().__init__(f"This test tried to reach {host}, which is outside this computer")


class BrowserOpened(RuntimeError):
    def __init__(self, url):
        super().__init__(f"This test would have opened a browser at {url}")


def _no_browser(url, *args, **options):
    raise BrowserOpened(url)


def _host_of(address):
    host = address[0] if isinstance(address, tuple) else address
    return host.decode() if isinstance(host, bytes) else host


@pytest.fixture(autouse=True)
def sandbox(monkeypatch, tmp_path_factory):
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("MIXDOWN_HOME", str(home / "installed"))
    monkeypatch.setenv("MIXDOWN_UPDATES", "off")
    monkeypatch.setattr("mixdown.cli.show_problem", lambda message: pytest.fail(f"a window would have opened: {message}"))
    monkeypatch.setenv("BROWSER", QUIET_BROWSER)
    monkeypatch.setattr(webbrowser, "open", _no_browser)
    real_connect = socket.socket.connect
    real_lookup = socket.getaddrinfo

    def connect(sock, address):
        if _host_of(address) not in LOOPBACK:
            raise OutsideWorld(_host_of(address))
        return real_connect(sock, address)

    def lookup(host, *args, **options):
        if host is not None and _host_of(host) not in LOOPBACK:
            raise OutsideWorld(_host_of(host))
        return real_lookup(host, *args, **options)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", lookup)


class FakeAudio:
    def __init__(self):
        self.failing = set()
        self.blocked = set()
        self.calls = []

    def fetch(self, track, path, on_progress):
        self.calls.append(track.number)
        if track.number in self.blocked:
            raise Blocked("YouTube is limiting requests")
        if track.number in self.failing:
            raise RuntimeError("Video unavailable")
        on_progress(50)
        path.write_bytes(b"fake mp3")


@pytest.fixture
def fake_audio():
    return FakeAudio()


@pytest.fixture
def tracks():
    return [
        Track(number=1, title="Salt Road", artist="The Marrow Kites", seconds=222),
        Track(number=2, title="Paper Lanterns", artist="Ivy Okafor", seconds=245),
        Track(number=3, title="Northbound", artist="Hollis Park", seconds=198),
    ]


@pytest.fixture
def tiny_mp3():
    return Path(__file__).parent / "tiny.mp3"
