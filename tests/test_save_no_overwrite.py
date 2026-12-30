import errno
import shutil

import pytest

from mixdown import folders
from mixdown.folders import FolderProblem, save_files


@pytest.fixture
def song(tmp_path):
    path = tmp_path / "work" / "one.mp3"
    path.parent.mkdir()
    path.write_bytes(b"the new song")
    return path


@pytest.fixture
def usb(tmp_path):
    folder = tmp_path / "usb"
    folder.mkdir()
    return folder


def names(folder):
    return sorted(path.name for path in folder.iterdir())


def test_existing_part_file_untouched(song, usb):
    (usb / "one.mp3.part").write_bytes(b"my unfinished download")
    assert save_files([(song, "one.mp3")], str(usb)) == {"saved": 1, "skipped": 0}
    assert (usb / "one.mp3.part").read_bytes() == b"my unfinished download"
    assert (usb / "one.mp3").read_bytes() == b"the new song"


def test_failed_save_keeps_part_file(song, usb, monkeypatch):
    (usb / "one.mp3.part").write_bytes(b"my unfinished download")

    def disk_full(from_path, to_path):
        raise OSError(errno.ENOSPC, "full")

    monkeypatch.setattr(folders, "_copy", disk_full)
    with pytest.raises(FolderProblem):
        save_files([(song, "one.mp3")], str(usb))
    assert names(usb) == ["one.mp3.part"]
    assert (usb / "one.mp3.part").read_bytes() == b"my unfinished download"


def test_file_appearing_mid_copy_kept(song, usb, monkeypatch):
    def copy_while_another_program_writes(from_path, to_path):
        shutil.copyfile(from_path, to_path)
        (usb / "one.mp3").write_bytes(b"someone else's file")

    monkeypatch.setattr(folders, "_copy", copy_while_another_program_writes)
    assert save_files([(song, "one.mp3")], str(usb)) == {"saved": 1, "skipped": 0}
    assert (usb / "one.mp3").read_bytes() == b"someone else's file"
    assert (usb / "one (2).mp3").read_bytes() == b"the new song"


def test_no_leftovers(song, usb):
    save_files([(song, "one.mp3")], str(usb))
    assert names(usb) == ["one.mp3"]


def test_concurrent_saves(song, usb, monkeypatch):
    working_files = []
    real_copy = folders._copy

    def remember(from_path, to_path):
        working_files.append(to_path)
        real_copy(from_path, to_path)

    monkeypatch.setattr(folders, "_copy", remember)
    save_files([(song, "one.mp3")], str(usb))
    (usb / "one.mp3").unlink()
    save_files([(song, "one.mp3")], str(usb))
    assert working_files[0] != working_files[1]
