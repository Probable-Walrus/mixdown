"""Refreshes the hashes in requirements.txt and requirements-dev.txt.

After changing a package's version in either file, run:  python scripts/lock.py
"""
import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent.parent
FILES = ["requirements.txt", "requirements-dev.txt"]
PIN = re.compile(r"^([A-Za-z0-9._-]+)==([^\s;\\]+)\s*(;[^\\]*)?")


def wheel_hashes(name, version):
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=30) as answer:
        files = json.load(answer)["urls"]
    hashes = sorted(file["digests"]["sha256"] for file in files if file["packagetype"] == "bdist_wheel")
    if not hashes:
        sys.exit(f"{name} {version} has no ready-built files on PyPI")
    return hashes


def pins_in(text):
    for line in text.splitlines():
        found = PIN.match(line)
        if found:
            yield found.group(1), found.group(2), (found.group(3) or "").strip()


def locked(text):
    kept = [line for line in text.splitlines() if line.startswith(("#", "-r "))]
    lines = [*kept, ""]
    for name, version, marker in pins_in(text):
        hashes = wheel_hashes(name, version)
        lines.append(f"{name}=={version} {marker}".rstrip() + " \\")
        lines.extend(f"    --hash=sha256:{value} \\" for value in hashes[:-1])
        lines.append(f"    --hash=sha256:{hashes[-1]}")
        print(f"{name} {version}: {len(hashes)} files")
    return "\n".join(lines) + "\n"


def main():
    for name in FILES:
        path = ROOT / name
        path.write_bytes(locked(path.read_text(encoding="utf-8")).encode("utf-8"))


if __name__ == "__main__":
    main()
