import errno
import shutil

import pytest

from mixdown.folders import (
    FolderProblem,
    SavedFolder,
    list_folder,
    save_files,
)


@pytest.fixture
def music(tmp_path):
    (tmp_path / "Rock").mkdir()
    (tmp_path / "jazz").mkdir()
    (tmp_path / ".hidden").mkdir()
    (tmp_path / "$RECYCLE.BIN").mkdir()
    (tmp_path / "System Volume Information").mkdir()
    (tmp_path / "song.mp3").write_bytes(b"x")
    return tmp_path


@pytest.fixture
def source(tmp_path_factory):
    folder = tmp_path_factory.mktemp("work")
    path = folder / "one.mp3"
    path.write_bytes(b"sound")
    return path


@pytest.fixture
def usb(tmp_path_factory):
    return tmp_path_factory.mktemp("usb")


class TestListing:
    def test_lists_folders_sorted(self, music):
        listing = list_folder(str(music))
        assert [folder["name"] for folder in listing["folders"]] == ["jazz", "Rock"]
        assert listing["folders"][0]["path"] == str(music / "jazz")

    def test_gives_the_way_up(self, music):
        listing = list_folder(str(music))
        assert listing["path"] == str(music)
        assert listing["parent"] == str(music.parent)

    def test_top_of_the_disk_has_no_parent(self, music):
        anchor = music.anchor
        assert list_folder(anchor)["parent"] == ""

    def test_empty_path_lists_places(self, monkeypatch):
        monkeypatch.setattr("mixdown.folders.places", lambda: [{"name": "E:\\", "path": "E:\\"}])
        assert list_folder("") == {"path": "", "parent": "", "folders": [{"name": "E:\\", "path": "E:\\"}]}

    @pytest.mark.parametrize("path", ["Music", "./Music", "..", "E:"])
    def test_partial_paths_are_refused(self, path):
        with pytest.raises(FolderProblem, match="full"):
            list_folder(path)

    def test_missing_folder(self, tmp_path):
        with pytest.raises(FolderProblem, match="available"):
            list_folder(str(tmp_path / "gone"))

    def test_a_file_is_not_a_folder(self, music):
        with pytest.raises(FolderProblem):
            list_folder(str(music / "song.mp3"))

    def test_null_character_is_refused(self, music):
        with pytest.raises(FolderProblem):
            list_folder(f"{music}/\0bad")

    def test_tilde_means_home(self, music, monkeypatch):
        monkeypatch.setenv("HOME", str(music))
        monkeypatch.setenv("USERPROFILE", str(music))
        assert list_folder("~")["path"] == str(music)


class TestSavedFolder:
    @pytest.fixture
    def saved(self, tmp_path):
        return SavedFolder(tmp_path / "settings" / "settings.json")

    def test_empty_at_first(self, saved):
        assert saved.get() == ""

    def test_remembered_by_a_new_instance(self, saved, usb):
        saved.set(str(usb))
        assert SavedFolder(saved.path).get() == str(usb)

    def test_non_ascii_folder_survives(self, saved, usb):
        folder = usb / "音楽"
        folder.mkdir()
        saved.set(str(folder))
        assert saved.get() == str(folder)

    def test_missing_folder_keeps_old(self, saved, usb):
        saved.set(str(usb))
        with pytest.raises(FolderProblem):
            saved.set(str(usb / "gone"))
        assert saved.get() == str(usb)

    def test_partial_path_is_refused(self, saved):
        with pytest.raises(FolderProblem, match="full"):
            saved.set("Music")

    @pytest.mark.parametrize("content", ["not json", "[]", "null", '{"save_folder": 3}'])
    def test_damaged_file_means_no_folder(self, saved, content):
        saved.path.parent.mkdir()
        saved.path.write_text(content)
        assert saved.get() == ""

    def test_unplugged_folder_remembered(self, saved, usb):
        saved.set(str(usb))
        shutil.rmtree(usb)
        assert saved.get() == str(usb)


class TestSaving:
    def test_copies_file(self, source, usb):
        assert save_files([(source, "one.mp3")], str(usb)) == {"saved": 1, "skipped": 0}
        assert (usb / "one.mp3").read_bytes() == b"sound"
        assert source.exists()

    def test_collection_gets_its_folder(self, source, usb):
        save_files([(source, "Low Tide/one.mp3")], str(usb))
        assert (usb / "Low Tide" / "one.mp3").exists()

    def test_save_again_skips(self, source, usb):
        save_files([(source, "one.mp3")], str(usb))
        assert save_files([(source, "one.mp3")], str(usb)) == {"saved": 0, "skipped": 1}
        assert [p.name for p in usb.iterdir()] == ["one.mp3"]

    def test_different_file_not_overwritten(self, source, usb):
        (usb / "one.mp3").write_bytes(b"something else entirely")
        save_files([(source, "one.mp3")], str(usb))
        assert (usb / "one.mp3").read_bytes() == b"something else entirely"
        assert (usb / "one (2).mp3").read_bytes() == b"sound"

    def test_no_partial_files_left(self, source, usb):
        save_files([(source, "one.mp3")], str(usb))
        assert not list(usb.glob("*.part"))

    def test_unplugged_drive(self, source, usb):
        gone = usb / "unplugged"
        with pytest.raises(FolderProblem, match="plugged in"):
            save_files([(source, "one.mp3")], str(gone))
        assert not gone.exists()

    @pytest.mark.parametrize("code, message", [
        (errno.ENOSPC, "space"),
        (errno.EACCES, "permission"),
        (errno.EROFS, "read-only"),
        (errno.EIO, "couldn't"),
    ])
    def test_copy_error_leaves_no_partial(self, source, usb, monkeypatch, code, message):
        def broken(from_path, to_path):
            to_path.write_bytes(b"half")
            raise OSError(code, "nope")

        monkeypatch.setattr("mixdown.folders._copy", broken)
        with pytest.raises(FolderProblem, match=message):
            save_files([(source, "one.mp3")], str(usb))
        assert list(usb.iterdir()) == []

    def test_error_reports_saved_count(self, source, usb, monkeypatch):
        real = __import__("mixdown.folders", fromlist=["_copy"])._copy
        calls = []

        def second_fails(from_path, to_path):
            calls.append(to_path)
            if len(calls) == 2:
                raise OSError(errno.ENOSPC, "full")
            real(from_path, to_path)

        monkeypatch.setattr("mixdown.folders._copy", second_fails)
        with pytest.raises(FolderProblem, match="1 "):
            save_files([(source, "one.mp3"), (source, "two.mp3")], str(usb))

    def test_missing_source_file(self, source, usb):
        source.unlink()
        with pytest.raises(FolderProblem):
            save_files([(source, "one.mp3")], str(usb))
