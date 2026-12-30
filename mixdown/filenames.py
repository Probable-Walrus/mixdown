import re

# Path characters, control characters, marks that reverse or hide text, and broken halves of characters.
UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069\ud800-\udfff]')
RESERVED = re.compile(
    r"(con|prn|aux|nul|conin\$|conout\$|com[0-9\u00b9\u00b2\u00b3]|lpt[0-9\u00b9\u00b2\u00b3])\s*(\..*)?",
    re.IGNORECASE,
)
MAX_BYTES = 150  # leaves room in Windows' 260-character paths
EXTENSION = ".mp3"
WINDOWS_PATH_LIMIT = 259
MIN_NAME = 8
FALLBACK = "Untitled"


def track_filename(track, numbered=True):
    parts = [clean(track.artist), clean(track.title)]
    name = " - ".join(part for part in parts if part) or FALLBACK
    if numbered:
        name = f"{track.number:03d} - {name}"
    return shorten(name, MAX_BYTES - len(EXTENSION)) + EXTENSION


def clean(text):
    name = UNSAFE.sub("", text).strip().rstrip(" .")
    return f"_{name}" if RESERVED.fullmatch(name) else name


def shorten(text, max_bytes):
    return text.encode(errors="ignore")[:max_bytes].decode(errors="ignore").rstrip(" .")


def _windows_length(text):
    return len(text.encode("utf-16-le", errors="ignore")) // 2


def fit_name(name, room):
    room = max(room, MIN_NAME)
    if _windows_length(name) <= room:
        return name
    stem, dot, extension = name.rpartition(".")
    keep = room - len(dot + extension)
    cut = stem.encode("utf-16-le", errors="ignore")[:keep * 2].decode("utf-16-le", errors="ignore")
    return cut.rstrip(" .") + dot + extension
