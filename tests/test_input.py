import pytest
from fastapi.testclient import TestClient

from mixdown.config import Settings
from mixdown.demo import DemoSource
from mixdown.errors import Blocked
from mixdown.filenames import clean
from mixdown.main import create_app
from mixdown.matcher import search_query
from mixdown.models import Track
from mixdown.youtube import explain

ORIGIN = "http://mixdown.localhost:8000"


def test_age_restricted_fails_one_track():
    error = explain("ERROR: [youtube] abc: Sign in to confirm your age. This video may be inappropriate for some users.")
    assert not isinstance(error, Blocked)
    assert "adults" in str(error)


class TestNames:
    @pytest.mark.parametrize(
        ("title", "expected"),
        [
            ("song\u202egpm.exe", "songgpm.exe"),
            ("a\u2066b\u2069c", "abc"),
            ("a\u200eb\u200fc", "abc"),
            ("tab\x7f\x85\x9fbed", "tabbed"),
        ],
    )
    def test_bidi_marks_removed(self, title, expected):
        assert clean(title) == expected

    def test_emoji_joiners_kept(self):
        family = "\U0001f468\u200d\U0001f469\u200d\U0001f467"
        assert clean(family) == family

    @pytest.mark.parametrize("name", ["CONIN$", "conout$", "COM\u00b9", "LPT\u00b2", "COM0", "con .txt", "con\ud800"])
    def test_reserved_names_prefixed(self, name):
        assert clean(name).startswith("_")

    def test_similar_names_kept(self):
        assert clean("Concrete") == "Concrete"
        assert clean("COM10") == "COM10"


def test_huge_title_cut():
    track = Track(number=1, title="- " + "remaster " * 5000, artist="x" * 5000, seconds=1)
    assert len(search_query(track)) <= 601


class TestBodySize:
    @pytest.fixture
    def page(self, tmp_path, fake_audio):
        app = create_app(Settings(demo=True, downloads=tmp_path), source=DemoSource(), audio=fake_audio)
        return TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN})

    @pytest.mark.parametrize(
        ("path", "body"),
        [
            ("/api/jobs", {"url": "https://youtu.be/" + "a" * 5000}),
            ("/api/classify", {"text": "a" * 5000}),
            ("/api/search", {"query": "a" * 5000}),
            ("/api/list/results", {"key": "a" * 5000}),
            ("/api/folders", {"path": "/" + "a" * 40000}),
            ("/api/save-folder", {"path": "/" + "a" * 40000}),
            ("/api/save", {"job": "a" * 5000}),
        ],
    )
    def test_oversized_refused(self, page, path, body):
        assert page.post(path, json=body).status_code == 422

    def test_normal_ok(self, page):
        assert page.post("/api/classify", json={"text": "salt road"}).json() == {"kind": "search"}
