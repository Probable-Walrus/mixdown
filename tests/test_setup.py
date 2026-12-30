import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent


def script(name):
    return (ROOT / "scripts" / name).read_text(encoding="utf-8")


def commands(name):
    """The script without its comment lines, so words in explanations don't count."""
    return "\n".join(line for line in script(name).splitlines() if not line.strip().lower().startswith("rem "))


def test_crlf():
    content = (ROOT / "scripts" / "setup.bat").read_bytes()
    assert content.count(b"\n") == content.count(b"\r\n")


def test_gitattributes():
    assert "*.bat text eol=crlf" in (ROOT / ".gitattributes").read_text(encoding="utf-8")


@pytest.fixture
def name():
    return "setup.bat"


class TestInstall:
    def test_modes(self, name):
        for choice in ("--dev", "--remove"):
            assert choice in script(name)

    def test_hashed_installs(self, name):
        installs = [line for line in commands(name).splitlines() if "pip install" in line and "-r requirements" in line]
        assert len(installs) == 2
        for line in installs:
            assert "--require-hashes" in line
            assert "--only-binary :all:" in line

    def test_own_install_offline(self, name):
        own = [line for line in commands(name).splitlines() if "pip install" in line and line.rstrip().endswith(" .")]
        assert own
        for line in own:
            assert "--no-index" in line
            assert "--no-deps" in line
            assert "--no-build-isolation" in line

    def test_no_unpinned_installs(self, name):
        unpinned = [
            line for line in commands(name).splitlines()
            if "pip install" in line and "--require-hashes" not in line and "--no-index" not in line
        ]
        assert unpinned == []
        assert "--upgrade" not in commands(name)

    def test_stops_running_copy_first(self, name):
        lines = commands(name).splitlines()
        stops = [i for i, line in enumerate(lines) if "-m mixdown --stop" in line]
        venv = next(i for i, line in enumerate(lines) if "-m venv" in line and "VENV" in line)
        delete = next(i for i, line in enumerate(lines) if "pyvenv.cfg" in line and "rmdir /s" in line)
        assert stops
        assert any(stop < delete for stop in stops)
        assert any(0 < venv - stop <= 2 for stop in stops)

    def test_no_system_changes(self, name):
        text = commands(name).lower()
        for word in ("pipx", "ensurepath", "setx", "reg add", "schtasks"):
            assert word not in text

    def test_asks_before_winget(self, name):
        text = commands(name)
        assert "--accept-package-agreements" not in text
        assert "--accept-source-agreements" not in text
        assert "choice /c YN" in text

    def test_remove_only_own_folders(self, name):
        deletes = [line for line in commands(name).splitlines() if "rmdir /s" in line]
        assert deletes
        for line in deletes:
            assert "pyvenv.cfg" in line or "build" in line or "state.json" in line

    def test_folder_overrides(self, name):
        assert "MIXDOWN_HOME" in script(name)
        assert "MIXDOWN_SHORTCUTS" in script(name)


class TestWindows:
    def test_no_current_dir_programs(self):
        lines = commands("setup.bat").splitlines()
        guard = next(i for i, line in enumerate(lines) if "NoDefaultCurrentDirectoryInExePath=1" in line)
        first_program = next(i for i, line in enumerate(lines) if re.match(r"\s*(call :|winget|py |python|ffmpeg|choice)", line))
        assert guard < first_program
        assert "where " not in commands("setup.bat")

    def test_winget_exact_ids(self):
        installs = [line for line in commands("setup.bat").splitlines() if "winget install" in line]
        assert len(installs) == 1
        assert "-e --source winget" in installs[0]
        assert "Python.Python.3.13" in script("setup.bat")
        assert "Gyan.FFmpeg" in script("setup.bat")

    def test_python_search(self):
        text = script("setup.bat")
        for place in ("call :try_python py", "call :try_python python", "%LOCALAPPDATA%\\Programs\\Python", "%ProgramFiles%\\Python"):
            assert place in text
        assert "sys.version_info >= (3, 11)" in text

    def test_python_must_exit_zero(self):
        assert 'if "%errorlevel%"=="0" set "PYTHON=%~1"' in script("setup.bat")

    def test_start_menu_entry(self):
        text = script("setup.bat")
        assert "Start Menu\\Programs" in text
        assert "Mixdown.lnk" in text
        assert "icon.ico" in text

    def test_shortcut_has_no_console(self):
        text = script("setup.bat")
        assert "--from-shortcut" not in text
        assert "Scripts\\mixdown.exe" in text
        assert "$s.Arguments = ''" in text  # an entry made by an older build had arguments; they must go
        project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        assert '[project.gui-scripts]\nmixdown = "mixdown.cli:main"' in project
        assert "[project.scripts]" not in project

    def test_exits_before_helpers(self):
        text = script("setup.bat")
        assert text.index("exit /b 0", text.index("echo Installed")) < text.index("\n:find_python")


def test_icons_exist():
    for name in ("icon.svg", "icon.ico"):
        assert (ROOT / "mixdown" / "web" / name).stat().st_size > 500
    assert (ROOT / "mixdown" / "web" / "icon.ico").read_bytes()[:4] == b"\x00\x00\x01\x00"


def test_requirements_hashed():
    for name in ("requirements.txt", "requirements-dev.txt"):
        lines = (ROOT / name).read_text(encoding="utf-8").splitlines()
        pins = [line for line in lines if line and not line.startswith(("#", " ", "-r"))]
        assert pins
        assert all(re.match(r"^[A-Za-z0-9._-]+==\S+ .*\\$", line) for line in pins)
        assert sum("--hash=sha256:" in line for line in lines) >= len(pins)


def test_stop_needs_lifetime_module(name):
    lines = commands(name).splitlines()
    for number, line in enumerate(lines):
        if "-m mixdown --stop" in line:
            assert "lifetime" in " ".join(lines[max(0, number - 1):number + 1])
