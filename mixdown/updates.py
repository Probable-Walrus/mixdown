"""Keeps yt-dlp up to date, as YouTube breaks old versions often.

A newer one goes into its own folder beside the install, is tried in a separate process, and only
then used. If it stops loading, Mixdown goes back to the installed one.
"""
import importlib
import importlib.metadata
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from mixdown.http import get_bytes

PACKAGE = "yt-dlp"
COMPANION = "yt-dlp-ejs"  # the scripts yt-dlp runs in deno; each yt-dlp release names the one version it needs
MODULES = ("yt_dlp", "yt_dlp_ejs")
PYPI = "https://pypi.org/pypi/{name}/json"
PYPI_RELEASE = "https://pypi.org/pypi/{name}/{version}/json"
CHECK_EVERY = 6 * 60 * 60
CHECK_AFTER_FAILURE = 60 * 60
INSTALL_SECONDS = 300
READY = "ready"
STATE = "state.json"
COMPANION_PIN = re.compile(r"^yt-dlp-ejs\s*==\s*([0-9.]+)")
MINIMUM_PYTHON = re.compile(r">=\s*(\d+)\.(\d+)")
TRY_IT = (
    "import sys; sys.path.insert(0, sys.argv[1]); import yt_dlp, yt_dlp_ejs; "
    "from yt_dlp.version import __version__; assert yt_dlp.YoutubeDL; print(__version__)"
)


def numbers(version):
    try:
        return tuple(int(part) for part in version.split("."))
    except ValueError:
        return ()


def fetch_json(url):
    return json.loads(get_bytes(url))


def installed_version():
    try:
        return importlib.metadata.version(PACKAGE)
    except importlib.metadata.PackageNotFoundError:
        return ""


def _wheel(files):
    wheels = [file for file in files if file.get("packagetype") == "bdist_wheel" and not file.get("yanked")]
    return wheels[0] if len(wheels) == 1 else None


def _python_is_new_enough(requirement):
    found = MINIMUM_PYTHON.search(requirement or "")
    return not found or sys.version_info[:2] >= (int(found.group(1)), int(found.group(2)))


def newest_release(fetch=fetch_json):
    """The newest yt-dlp on PyPI and the companion it names, with hashes. None if it can't be used here."""
    package = fetch(PYPI.format(name=PACKAGE))
    version = package["info"]["version"]
    wheel = _wheel(package["urls"])
    pins = [COMPANION_PIN.match(line) for line in package["info"].get("requires_dist") or []]
    companion_version = next((pin.group(1) for pin in pins if pin), None)
    if not numbers(version) or not wheel or not companion_version:
        return None
    if not _python_is_new_enough(package["info"].get("requires_python")):
        return None
    companion = _wheel(fetch(PYPI_RELEASE.format(name=COMPANION, version=companion_version))["urls"])
    if not companion:
        return None
    return {
        "version": version,
        "pins": [
            (PACKAGE, version, wheel["digests"]["sha256"]),
            (COMPANION, companion_version, companion["digests"]["sha256"]),
        ],
    }


def _hidden():
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}


def install_into(folder, pins, run=subprocess.run):
    wanted = folder / "wanted.txt"
    wanted.write_text("".join(f"{name}=={version} --hash=sha256:{digest}\n" for name, version, digest in pins))
    command = [
        sys.executable, "-P", "-m", "pip", "install", "--disable-pip-version-check", "--no-input", "--quiet",
        "--no-deps", "--only-binary", ":all:", "--require-hashes", "--target", str(folder), "-r", str(wanted),
    ]
    return run(command, capture_output=True, text=True, timeout=INSTALL_SECONDS, **_hidden())


def version_that_loads(folder, run=subprocess.run):
    """In a process of its own, so a broken release never reaches this one."""
    command = [sys.executable, "-P", "-c", TRY_IT, str(folder)]
    tried = run(command, capture_output=True, text=True, timeout=INSTALL_SECONDS, **_hidden())
    return tried.stdout.strip() if tried.returncode == 0 else ""


class Gate:
    """Lets downloads finish before yt-dlp is replaced, and holds new ones until it is."""

    def __init__(self):
        self._changed = threading.Condition()
        self._using = 0
        self._replacing = False

    @contextmanager
    def using(self):
        with self._changed:
            self._changed.wait_for(lambda: not self._replacing)
            self._using += 1
        try:
            yield
        finally:
            with self._changed:
                self._using -= 1
                self._changed.notify_all()

    def replace(self, action):
        with self._changed:
            self._replacing = True
            try:
                self._changed.wait_for(lambda: self._using == 0)
                action()
            finally:
                self._replacing = False
                self._changed.notify_all()


GATE = Gate()


def forget_loaded():
    for name in [name for name in sys.modules if name.split(".")[0] in MODULES]:
        del sys.modules[name]
    importlib.invalidate_caches()


class Updater:
    def __init__(self, folder, base_version=None, fetch=fetch_json, install=install_into, try_it=version_that_loads,
                 clock=time.time, gate=GATE, log=print):
        self.folder = Path(folder)
        self.base_version = installed_version() if base_version is None else base_version
        self.fetch = fetch
        self.install = install
        self.try_it = try_it
        self.clock = clock
        self.gate = gate
        self.log = log
        self.in_use = None
        self._wake = threading.Event()
        self._stopped = False

    def _ready_versions(self):
        if not self.folder.is_dir():
            return []
        found = [entry for entry in self.folder.iterdir() if (entry / READY).is_file() and numbers(entry.name)]
        return sorted(found, key=lambda entry: numbers(entry.name))

    def _state(self):
        try:
            state = json.loads((self.folder / STATE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return state if isinstance(state, dict) else {}

    def _remember(self, **changes):
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / STATE).write_text(json.dumps(self._state() | changes), encoding="utf-8")

    def version(self):
        return self.in_use.name if self.in_use else self.base_version

    def use_newest(self):
        ready = self._ready_versions()
        newest = ready[-1] if ready and numbers(ready[-1].name) > numbers(self.base_version) else None
        if self.folder.is_dir():
            for entry in self.folder.iterdir():
                if entry.is_dir() and entry != newest and entry != self.in_use:
                    shutil.rmtree(entry, ignore_errors=True)
        if newest and newest != self.in_use:
            self._switch_to(newest)
        return self.version()

    def _switch_to(self, folder):
        def switch():
            if self.in_use and str(self.in_use) in sys.path:
                sys.path.remove(str(self.in_use))
            forget_loaded()
            if folder:
                sys.path.insert(0, str(folder))
            self.in_use = folder

        self.gate.replace(switch)

    def go_back(self):
        broken = self.in_use
        self._switch_to(None)
        if broken:
            self._remember(broken=broken.name)
            shutil.rmtree(broken, ignore_errors=True)

    def is_due(self, every=CHECK_EVERY):
        return self.clock() - self._state().get("checked", 0) >= every

    def check(self):
        """Returns the new version if it changed."""
        self._remember(checked=self.clock())
        release = self.fetch_release()
        if not release or numbers(release["version"]) <= numbers(self.version()):
            return None
        if release["version"] == self._state().get("broken"):
            return None
        self.folder.mkdir(parents=True, exist_ok=True)
        working = Path(tempfile.mkdtemp(prefix="getting-", dir=self.folder))
        try:
            outcome = self.install(working, release["pins"])
            if outcome.returncode != 0:
                self.log(f"yt-dlp {release['version']} could not be installed: {outcome.stderr.strip()[-500:]}")
                return None
            if self.try_it(working) != release["version"]:
                self.log(f"yt-dlp {release['version']} did not load, so it was left out")
                self._remember(broken=release["version"])
                return None
            (working / READY).write_text(release["version"])
            target = self.folder / release["version"]
            shutil.rmtree(target, ignore_errors=True)
            working.rename(target)
        finally:
            shutil.rmtree(working, ignore_errors=True)
        self.log(f"yt-dlp updated from {self.version()} to {release['version']}")
        return self.use_newest()

    def fetch_release(self):
        try:
            return newest_release(self.fetch)
        except (OSError, ValueError, KeyError, TypeError) as problem:
            self.log(f"The yt-dlp update check did not work: {problem}")
            return None

    def check_soon(self):
        """An outdated yt-dlp is the usual reason a download fails."""
        if self.is_due(CHECK_AFTER_FAILURE):
            self._wake.set()

    def stop(self):
        self._stopped = True
        self._wake.set()

    def keep_current(self, on_update=lambda: None):
        while not self._stopped:
            if self.is_due(CHECK_AFTER_FAILURE if self._wake.is_set() else CHECK_EVERY):
                try:
                    if self.check():
                        on_update()
                except Exception as problem:  # a failed update must never stop Mixdown
                    self.log(f"The yt-dlp update did not work: {problem}")
            self._wake.clear()
            self._wake.wait(timeout=CHECK_EVERY)
