import json
import subprocess
import sys
from pathlib import Path

import pytest

from mixdown import cli
from mixdown.demo import DemoAudio
from mixdown.folders import native_folder_picker
from mixdown.models import Track
from mixdown.youtube import _download_options, deno_path

SUFFIX = ".exe" if sys.platform == "win32" else ""


def plant(folder, name):
    program = folder / f"{name}{SUFFIX}"
    program.write_bytes(b"not a real program")
    program.chmod(0o755)
    return program


@pytest.fixture
def start_folder(tmp_path, monkeypatch):
    folder = tmp_path / "start"
    folder.mkdir()
    monkeypatch.chdir(folder)
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)  # as in an ordinary terminal
    return folder


@pytest.fixture
def installed(tmp_path, monkeypatch):
    folder = tmp_path / "installed"
    folder.mkdir()
    monkeypatch.setenv("PATH", str(folder))
    monkeypatch.setattr(sys, "executable", str(folder / f"python{SUFFIX}"))
    return folder


@pytest.fixture
def launched(monkeypatch):
    served = []
    monkeypatch.setattr(cli, "running_address", lambda: "")
    monkeypatch.setattr(cli, "claim_ports", lambda: [])
    monkeypatch.setattr(cli, "start_updates", lambda settings, app: None)
    monkeypatch.setattr(cli, "serve", lambda app, listeners: served.append(app))
    monkeypatch.setattr(cli, "has_terminal", lambda: True)
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: None)
    monkeypatch.setattr(cli, "open_page", lambda address: None)
    return served


def test_deno_in_start_folder_ignored(start_folder, installed):
    plant(start_folder, "deno")
    assert deno_path() is None


def test_deno_beside_python_used(start_folder, installed):
    plant(start_folder, "deno")
    real = plant(installed, "deno")
    assert deno_path() == str(real)


def test_no_deno_means_no_search(start_folder, installed):
    plant(start_folder, "deno")
    assert _download_options(str(start_folder), lambda update: None)["js_runtimes"] == {}


def test_ffmpeg_location_passed(start_folder, installed):
    plant(start_folder, "ffmpeg")
    real = plant(installed, "ffmpeg")
    options = _download_options(str(start_folder), lambda update: None)
    assert options["ffmpeg_location"] == str(real.parent)


def test_demo_uses_full_ffmpeg_path(start_folder, installed, monkeypatch, tmp_path):
    plant(start_folder, "ffmpeg")
    real = plant(installed, "ffmpeg")
    commands = []
    monkeypatch.setattr("mixdown.demo.subprocess.run", lambda command, **options: commands.append(command))
    track = Track(number=1, title="Salt Road", artist="The Marrow Kites", seconds=1)
    DemoAudio(step_seconds=0).fetch(track, tmp_path / "song.mp3", lambda percent: None)
    assert commands[0][0] == str(real)


def test_ffmpeg_in_start_folder_ignored(start_folder, installed, launched):
    plant(start_folder, "ffmpeg")
    with pytest.raises(SystemExit, match="ffmpeg"):
        cli.main()
    assert launched == []


def test_leaves_start_folder(start_folder, installed, launched):
    plant(installed, "ffmpeg")
    cli.main()
    assert Path.cwd() == installed
    assert len(launched) == 1


def test_folder_dialog_uses_dash_p():
    commands = []

    def run(command, **options):
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps({"path": ""}), stderr="")

    native_folder_picker("", run=run)
    assert commands[0][:4] == [sys.executable, "-P", "-m", "mixdown.folder_dialog"]
