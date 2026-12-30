import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

PORT = 8000  # shows whether Mixdown is already running
WEB_PORT = 80  # only when it's free, so the address needs no number
HOST = "127.0.0.1"
NAME = "mixdown.localhost"
LOCAL_NAMES = (NAME, HOST, "localhost", "[::1]")


def address_of(name, port):
    return f"http://{name}" if port == WEB_PORT else f"http://{name}:{port}"


def local_addresses(ports):
    return frozenset(address_of(name, port) for name in LOCAL_NAMES for port in ports)


ADDRESS = address_of(NAME, PORT)


def data_folder(env=os.environ):
    if env.get("MIXDOWN_HOME"):
        return Path(env["MIXDOWN_HOME"])
    if sys.platform == "win32":
        return Path(env.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Mixdown"
    return Path(env.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "mixdown"


@dataclass(frozen=True)
class Settings:
    demo: bool = False
    downloads: Path = field(default_factory=lambda: Path.home() / "Mixdown")
    origins: frozenset[str] = local_addresses([PORT])
    address: str = ADDRESS
    native_picker: bool = False

    @property
    def hosts(self):
        return {urlsplit(origin).netloc for origin in self.origins}

    @classmethod
    def from_env(cls, env=os.environ, ports=(PORT,)):
        return cls(
            demo=env.get("DEMO_MODE") == "1",
            origins=local_addresses(ports),
            address=address_of(NAME, WEB_PORT if WEB_PORT in ports else PORT),
            native_picker=sys.platform == "win32",
        )
