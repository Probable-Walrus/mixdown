import os
import sys
from pathlib import Path


def find_program(name, folders=None):
    """Full path of a program on PATH. The current folder is never searched."""
    file_name = f"{name}.exe" if sys.platform == "win32" else name
    if folders is None:
        folders = os.environ.get("PATH", "").split(os.pathsep)
    for folder in folders:
        program = Path(folder) / file_name
        if folder and program.is_absolute() and program.is_file() and os.access(program, os.X_OK):
            return str(program)
    return None
