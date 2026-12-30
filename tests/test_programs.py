import sys

from mixdown.programs import find_program

SUFFIX = ".exe" if sys.platform == "win32" else ""


def program_in(folder, name="tool"):
    folder.mkdir(exist_ok=True)
    program = folder / f"{name}{SUFFIX}"
    program.write_bytes(b"program")
    program.chmod(0o755)
    return program


def test_finds_program(tmp_path):
    program = program_in(tmp_path / "bin")
    assert find_program("tool", [str(tmp_path / "other"), str(tmp_path / "bin")]) == str(program)


def test_searches_path(tmp_path, monkeypatch):
    program = program_in(tmp_path / "bin")
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    assert find_program("tool") == str(program)


def test_missing_program(tmp_path):
    assert find_program("tool", [str(tmp_path)]) is None


def test_relative_folders_skipped(tmp_path, monkeypatch):
    program_in(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert find_program("tool", ["", ".", "bin/.."]) is None


def test_folder_is_not_a_program(tmp_path):
    (tmp_path / f"tool{SUFFIX}").mkdir()
    assert find_program("tool", [str(tmp_path)]) is None
