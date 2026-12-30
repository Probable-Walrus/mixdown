import subprocess
import sys
import threading

import pytest

from mixdown import updates, youtube
from mixdown.errors import SourceError
from mixdown.updates import Gate, Updater, install_into, newest_release, numbers, version_that_loads

OLD, NEW = "2026.12.6", "2026.12.12"
PACKAGE_URL = "https://pypi.org/pypi/yt-dlp/json"
COMPANION_URL = "https://pypi.org/pypi/yt-dlp-ejs/0.9.0/json"


def wheel(digest, **changes):
    return {"packagetype": "bdist_wheel", "yanked": False, "digests": {"sha256": digest}} | changes


def pypi(version=NEW, python=">=3.11", files=None, needs=("yt-dlp-ejs==0.9.0; extra == \"default\"",)):
    files = [wheel("aaa"), {"packagetype": "sdist", "digests": {"sha256": "sss"}}] if files is None else files
    package = {"info": {"version": version, "requires_python": python, "requires_dist": list(needs)}, "urls": files}
    return {PACKAGE_URL: package, COMPANION_URL: {"urls": [wheel("bbb")]}}


def fetching(pages):
    return lambda url: pages[url]


class TestVersions:
    def test_compare(self):
        assert numbers(NEW) > numbers(OLD)
        assert numbers("2026.12.12") > numbers("2026.9.30")

    def test_non_numeric(self):
        assert numbers("2027.1.1rc1") == ()
        assert not numbers("2027.1.1rc1") > numbers(OLD)


class TestRelease:
    def test_pins_with_hashes(self):
        release = newest_release(fetching(pypi()))
        assert release == {"version": NEW, "pins": [("yt-dlp", NEW, "aaa"), ("yt-dlp-ejs", "0.9.0", "bbb")]}

    @pytest.mark.parametrize("pages", [
        pypi(files=[wheel("aaa", yanked=True)]),
        pypi(files=[{"packagetype": "sdist", "digests": {"sha256": "sss"}}]),
        pypi(python=">=3.99"),
        pypi(needs=["requests>=2.32"]),
        pypi(version="2027.1.1rc1"),
    ], ids=["withdrawn", "nothing ready-built", "needs a newer Python", "names no companion", "not a plain release"])
    def test_unusable_release(self, pages):
        assert newest_release(fetching(pages)) is None


def fake_install(result=0):
    def install(folder, pins):
        (folder / "yt_dlp").mkdir()
        (folder / "yt_dlp" / "__init__.py").write_text(f"VERSION = {pins[0][1]!r}\n")
        return subprocess.CompletedProcess([], result, stdout="", stderr="no room on the disk")

    return install


class Clock:
    now = 1_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def untouched():
    """Whatever a test does to this Python's own yt-dlp is undone afterwards."""
    before = list(sys.path)
    yield
    sys.path[:] = before
    updates.forget_loaded()


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def updater(tmp_path, clock, untouched):
    said = []
    made = Updater(
        tmp_path / "updates", base_version=OLD, fetch=fetching(pypi()), install=fake_install(),
        try_it=lambda folder: NEW, clock=clock, gate=Gate(), log=said.append,
    )
    made.said = said
    return made


class TestCheck:
    def test_update(self, updater):
        assert updater.check() == NEW
        folder = updater.folder / NEW
        assert (folder / "ready").is_file()
        assert updater.version() == NEW
        assert sys.path[0] == str(folder)

    def test_already_newest(self, updater):
        updater.base_version = NEW
        assert updater.check() is None
        assert not updater.folder.exists() or not any(entry.is_dir() for entry in updater.folder.iterdir())

    def test_failed_install(self, updater):
        updater.install = fake_install(result=1)
        assert updater.check() is None
        assert [entry.name for entry in updater.folder.iterdir()] == ["state.json"]
        assert updater.version() == OLD
        assert "no room on the disk" in updater.said[0]

    def test_broken_release(self, updater):
        tried = []
        updater.try_it = lambda folder: tried.append(folder) or ""
        assert updater.check() is None
        assert updater.version() == OLD
        assert updater.check() is None
        assert len(tried) == 1

    def test_version_mismatch(self, updater):
        updater.try_it = lambda folder: OLD
        assert updater.check() is None
        assert updater.version() == OLD

    def test_offline(self, updater):
        def offline(url):
            raise OSError("no network")

        updater.fetch = offline
        assert updater.check() is None
        assert updater.version() == OLD

    def test_bad_answer(self, updater):
        updater.fetch = lambda url: {"unexpected": True}
        assert updater.check() is None


def ready(folder, version):
    made = folder / version
    (made / "yt_dlp").mkdir(parents=True)
    (made / "yt_dlp" / "__init__.py").write_text(f"VERSION = {version!r}\n")
    (made / "ready").write_text(version)
    return made


class TestStartup:
    def test_uses_newest(self, updater):
        ready(updater.folder, "2026.12.9")
        newest = ready(updater.folder, NEW)
        assert updater.use_newest() == NEW
        assert sys.path[0] == str(newest)

    def test_cleans_up(self, updater):
        ready(updater.folder, "2026.12.9")
        ready(updater.folder, NEW)
        (updater.folder / "getting-abc123" / "yt_dlp").mkdir(parents=True)
        updater.use_newest()
        assert sorted(entry.name for entry in updater.folder.iterdir() if entry.is_dir()) == [NEW]

    def test_older_than_installed(self, updater):
        ready(updater.folder, "2026.11.1")
        assert updater.use_newest() == OLD
        assert not (updater.folder / "2026.11.1").exists()

    def test_no_updates(self, updater):
        before = list(sys.path)
        assert updater.use_newest() == OLD
        assert sys.path == before


class TestSwitch:
    def test_switch_and_go_back(self, updater):
        import yt_dlp as installed

        ready(updater.folder, NEW)
        updater.use_newest()
        import yt_dlp as updated

        assert updated.VERSION == NEW
        assert str(updater.folder) in updated.__file__

        updater.go_back()
        import yt_dlp as restored

        assert restored.__file__ == installed.__file__
        assert not (updater.folder / NEW).exists()
        assert updater.version() == OLD

    def test_broken_not_refetched(self, updater):
        ready(updater.folder, NEW)
        updater.use_newest()
        updater.go_back()
        assert updater.check() is None
        assert updater.version() == OLD


class TestGate:
    def test_replace_waits(self):
        gate = Gate()
        order = []
        started, finish = threading.Event(), threading.Event()

        def download():
            with gate.using():
                started.set()
                finish.wait(timeout=5)
                order.append("download finished")

        def later_download():
            with gate.using():
                order.append("later download ran")

        first = threading.Thread(target=download)
        first.start()
        assert started.wait(timeout=5)
        replacing = threading.Thread(target=lambda: gate.replace(lambda: order.append("replaced")))
        replacing.start()
        while not gate._replacing:
            threading.Event().wait(0.01)
        later = threading.Thread(target=later_download)
        later.start()
        threading.Event().wait(0.1)
        assert order == []
        finish.set()
        for thread in (first, replacing, later):
            thread.join(timeout=5)
        assert order == ["download finished", "replaced", "later download ran"]

    def test_failed_replace_unblocks(self):
        gate = Gate()

        def explode():
            raise RuntimeError("could not switch")

        with pytest.raises(RuntimeError):
            gate.replace(explode)
        with gate.using():
            pass


class TestInstall:
    def test_pip_command(self, tmp_path):
        commands = []

        def run(command, **options):
            commands.append((command, options))
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

        install_into(tmp_path, [("yt-dlp", NEW, "aaa"), ("yt-dlp-ejs", "0.9.0", "bbb")], run=run)
        command, options = commands[0]
        assert command[:4] == [sys.executable, "-P", "-m", "pip"]
        for flag in ("--require-hashes", "--no-deps", "--only-binary", ":all:", "--target", str(tmp_path)):
            assert flag in command
        wanted = (tmp_path / "wanted.txt").read_text().splitlines()
        assert wanted == [f"yt-dlp=={NEW} --hash=sha256:aaa", "yt-dlp-ejs==0.9.0 --hash=sha256:bbb"]
        assert options["timeout"] > 0

    def test_trial_process(self, tmp_path):
        commands = []

        def run(command, **options):
            commands.append(command)
            return subprocess.CompletedProcess(command, 0, stdout=f"{NEW}\n", stderr="")

        assert version_that_loads(tmp_path, run=run) == NEW
        assert commands[0][:3] == [sys.executable, "-P", "-c"]
        assert commands[0][-1] == str(tmp_path)

    def test_trial_failure(self, tmp_path):
        def run(command, **options):
            return subprocess.CompletedProcess(command, 1, stdout="Traceback", stderr="")

        assert version_that_loads(tmp_path, run=run) == ""

    def test_trial_empty_folder(self, tmp_path):
        assert version_that_loads(tmp_path / "nothing-here") != NEW


class TestLazyImport:
    def test_not_imported_at_start(self):
        source = (youtube.__file__ and open(youtube.__file__, encoding="utf-8").read())
        top = source[:source.index("\ndef ")]
        assert "import yt_dlp" not in top and "from yt_dlp" not in top

    def test_falls_back(self, monkeypatch, untouched):
        recovered = []

        def recover():
            recovered.append(True)
            del sys.modules["yt_dlp"]

        monkeypatch.setitem(sys.modules, "yt_dlp", None)  # importing it now fails, as a damaged update would
        monkeypatch.setattr(youtube, "recover", recover)
        assert youtube._with_yt_dlp(lambda yt_dlp: yt_dlp.__name__) == "yt_dlp"
        assert recovered == [True]

    def test_no_fallback(self, monkeypatch, untouched):
        monkeypatch.setitem(sys.modules, "yt_dlp", None)
        monkeypatch.setattr(youtube, "recover", None)
        with pytest.raises(ImportError):
            youtube._with_yt_dlp(lambda yt_dlp: None)

    def test_download_error_after_swap(self):
        class DownloadError(Exception):
            pass

        DownloadError.__module__ = "yt_dlp.utils"

        def extract(url):
            raise DownloadError("ERROR: [youtube] abc: Video unavailable. This video is private")

        with pytest.raises(SourceError, match="Video unavailable"):
            youtube.YouTubeSearch(extract=extract).search("salt road", 3)

    def test_other_errors(self):
        def extract(url):
            raise KeyError("something else")

        with pytest.raises(KeyError):
            youtube.YouTubeSearch(extract=extract).search("salt road", 3)
