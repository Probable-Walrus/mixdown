import ssl
import urllib.error
import urllib.parse
import urllib.request

import certifi

TIMEOUT_SECONDS = 20
MAX_BYTES = 10 * 1024 * 1024
USER_AGENT = "Mozilla/5.0"
PICTURE_HOSTS = ("scdn.co", "spotifycdn.com", "ytimg.com", "googleusercontent.com", "ggpht.com")


class HttpError(Exception):
    def __init__(self, status):
        super().__init__(f"HTTP {status}")
        self.status = status


class TooLarge(OSError):
    pass


def make_context():
    context = ssl.create_default_context()
    try:  # Windows only fetches some root certificates once a program it knows asks for them
        context.load_verify_locations(cafile=certifi.where())
    except OSError:
        pass
    return context


def _opener():
    """https only: file:, ftp: and plain http all fail."""
    opener = urllib.request.OpenerDirector()
    opener.add_handler(urllib.request.HTTPSHandler(context=make_context()))
    opener.add_handler(urllib.request.HTTPDefaultErrorHandler())
    opener.add_handler(urllib.request.HTTPErrorProcessor())
    opener.add_handler(urllib.request.UnknownHandler())
    opener.add_handler(urllib.request.HTTPRedirectHandler())
    return opener


def _send(request):
    try:
        with _opener().open(request, timeout=TIMEOUT_SECONDS) as response:
            body = response.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as error:
        raise HttpError(error.code) from error
    if len(body) > MAX_BYTES:
        raise TooLarge("The answer was too large")
    return body


def is_picture_address(url):
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname or ""
    except (AttributeError, TypeError, ValueError):
        return False
    is_known_host = any(host == known or host.endswith(f".{known}") for known in PICTURE_HOSTS)
    return parts.scheme == "https" and is_known_host and not parts.username


def get_bytes(url):
    return _send(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}))


def get_text(url):
    return get_bytes(url).decode(errors="replace")
