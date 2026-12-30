import os
import time
import io
import zipfile

import pytest

from mixdown.archive import safe_zip_name, stream_zip


@pytest.fixture
def files(tmp_path):
    first = tmp_path / "001 - Ivy - Salt Road.mp3"
    second = tmp_path / "002 - Ivy - Northbound.mp3"
    first.write_bytes(b"first song")
    second.write_bytes(b"second song" * 100_000)
    return [first, second]


def read_zip(files):
    return zipfile.ZipFile(io.BytesIO(b"".join(stream_zip(files))))


def test_zip_keeps_names_and_contents(files):
    archive = read_zip(files)
    assert archive.namelist() == [path.name for path in files]
    assert archive.read(files[0].name) == b"first song"
    assert archive.read(files[1].name) == files[1].read_bytes()


def test_zip_passes_its_own_check(files):
    assert read_zip(files).testzip() is None


def test_zip_arrives_in_pieces(files):
    assert len([piece for piece in stream_zip(files) if piece]) > 1


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Long Drive Home", "Long Drive Home.zip"),
        ("AC/DC: Best?", "ACDC Best.zip"),
        ("???", "Mixdown.zip"),
    ],
)
def test_zip_names_are_safe(title, expected):
    assert safe_zip_name(title) == expected


class TestStrangeNames:
    def test_japanese_names(self, tmp_path):
        path = tmp_path / "001 - 夜明け.mp3"
        path.write_bytes(b"song")
        assert read_zip([path]).namelist() == ["001 - 夜明け.mp3"]

    @pytest.mark.parametrize("title", ["x" * 500, "音" * 200, "🎵" * 100])
    def test_long_titles(self, title):
        name = safe_zip_name(title)
        assert len(name.encode()) <= 255
        assert name.endswith(".zip")
        assert "�" not in name

    def test_line_breaks_are_removed(self):
        assert safe_zip_name("Long\nDrive") == "LongDrive.zip"

    def test_empty_zip_is_valid(self):
        assert read_zip([]).namelist() == []


def test_zip_keeps_each_file_date(files):
    os.utime(files[0], (1_700_000_000, 1_700_000_000))
    year = read_zip(files).getinfo(files[0].name).date_time[0]
    assert year == time.localtime(1_700_000_000).tm_year
