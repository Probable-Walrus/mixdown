import errno
import filecmp
import getpass
import json
import os
import secrets
import shutil
import string
import subprocess
import sys
from pathlib import Path

from mixdown.filenames import WINDOWS_PATH_LIMIT, fit_name

SYSTEM_FOLDERS = {"$recycle.bin", "system volume information"}
FLOPPY_LETTERS = "AB"
NEED_FULL_PATH = "Type the full path to the folder"
PARTIAL = ".part"


class FolderProblem(Exception):
    pass


class NoNativePicker(Exception):
    pass


def native_folder_picker(initial, run=subprocess.run):
    command = [sys.executable, "-P", "-m", "mixdown.folder_dialog", initial]  # -P: don't import from the start folder
    options = {"capture_output": True, "text": True, "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    try:
        finished = run(command, **options)
        if finished.returncode != 0:
            raise NoNativePicker()
        chosen = json.loads(finished.stdout)["path"]
    except (OSError, ValueError, KeyError) as error:
        raise NoNativePicker() from error
    return str(Path(chosen)) if chosen else ""


def _full_path(text):
    if "\0" in text:
        raise FolderProblem("That folder path isn't valid")
    path = Path(text.strip()).expanduser()
    if not path.is_absolute():
        raise FolderProblem(NEED_FULL_PATH)
    return path


def _place(name, path):
    return {"name": name, "path": str(path)}


def windows_places(exists=os.path.exists):
    letters = [letter for letter in string.ascii_uppercase if letter not in FLOPPY_LETTERS]
    drives = [f"{letter}:\\" for letter in letters]
    return [_place(drive, drive) for drive in drives if exists(drive)]


def _folders_in(folder):
    return sorted(path for path in folder.glob("*") if path.is_dir())


def linux_places(home=None, user=None, root=Path("/")):
    home = home or Path.home()
    user = user or getpass.getuser()
    mounts = [root / "media" / user, root / "run" / "media" / user, root / "mnt"]
    drives = [drive for mount in mounts for drive in _folders_in(mount)]
    return [_place("Home", home), *(_place(drive.name, drive) for drive in drives)]


def places():
    if sys.platform == "win32":
        return [_place("Home", Path.home()), *windows_places()]
    return linux_places()


def _is_shown(entry):
    try:
        is_folder = entry.is_dir()
    except OSError:
        return False
    return is_folder and not entry.name.startswith(".") and entry.name.casefold() not in SYSTEM_FOLDERS


def _subfolders(path):
    try:
        with os.scandir(path) as entries:
            return sorted(
                (_place(entry.name, entry.path) for entry in entries if _is_shown(entry)),
                key=lambda folder: folder["name"].casefold(),
            )
    except OSError as error:
        raise FolderProblem(f"{path} can't be opened") from error


def list_folder(text):
    if not text.strip():
        return {"path": "", "parent": "", "folders": places()}
    path = _full_path(text)
    if not path.is_dir():
        raise FolderProblem(f"{path} isn't available")
    parent = "" if path.parent == path else str(path.parent)
    return {"path": str(path), "parent": parent, "folders": _subfolders(path)}


class SavedFolder:
    def __init__(self, path):
        self.path = Path(path)

    def get(self):
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ""
        folder = saved.get("save_folder") if isinstance(saved, dict) else ""
        return folder if isinstance(folder, str) else ""

    def set(self, text):
        folder = _full_path(text)
        if not folder.is_dir():
            raise FolderProblem(f"{folder} isn't available")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"save_folder": str(folder)}), encoding="utf-8")
        os.replace(temporary, self.path)
        return str(folder)


def _copy(source, target):
    shutil.copyfile(source, target)


def _free_name(source, target):
    candidate = target
    number = 1
    while candidate.exists():
        if filecmp.cmp(source, candidate, shallow=False):
            return None
        number += 1
        candidate = target.with_name(f"{target.stem} ({number}){target.suffix}")
    return candidate


def _new_working_file(folder):
    while True:
        partial = folder / f".mixdown-{secrets.token_hex(6)}{PARTIAL}"
        try:
            partial.open("xb").close()  # fails rather than reuse a file that is already there
            return partial
        except FileExistsError:
            continue


def _move_without_replacing(partial, final):
    if sys.platform == "win32":
        return os.rename(partial, final)  # Windows refuses to rename onto an existing file
    try:
        os.link(partial, final)
    except FileExistsError:
        raise
    except OSError:  # FAT and exFAT drives can't link, so this is the nearest they allow
        if final.exists():
            raise FileExistsError(final)
        return os.rename(partial, final)
    partial.unlink()


def _save_one(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    room = WINDOWS_PATH_LIMIT - len(str(target.parent)) - 1 - len(PARTIAL)
    target = target.with_name(fit_name(target.name, room))
    if _free_name(source, target) is None:
        return "skipped"
    partial = _new_working_file(target.parent)
    try:
        _copy(source, partial)
        while True:
            final = _free_name(source, target)
            if final is None:
                partial.unlink()
                return "skipped"
            try:
                _move_without_replacing(partial, final)
                return "saved"
            except FileExistsError:
                continue  # another program took that name during the copy
    except OSError:
        partial.unlink(missing_ok=True)
        raise


def _reason(error, folder):
    reasons = {
        errno.ENOSPC: f"There isn't enough space in {folder}",
        errno.EACCES: f"Mixdown doesn't have permission to write to {folder}",
        errno.EPERM: f"Mixdown doesn't have permission to write to {folder}",
        errno.EROFS: f"{folder} is read-only",
        errno.ENAMETOOLONG: f"The path to {folder} is too long for some of these files",
    }
    return reasons.get(error.errno, f"Mixdown couldn't finish saving to {folder}. Check it's still plugged in")


def save_files(entries, folder):
    root = Path(folder)
    if not root.is_dir():
        raise FolderProblem(f"{folder} isn't available. Check the drive is plugged in.")
    counts = {"saved": 0, "skipped": 0}
    for source, name in entries:
        try:
            counts[_save_one(source, root / name)] += 1
        except OSError as error:
            done = f" {counts['saved']} saved before this." if counts["saved"] else ""
            raise FolderProblem(f"{_reason(error, folder)}.{done}") from error
    return counts
