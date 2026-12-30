import os
import socket
import webbrowser

import pytest

from mixdown.config import Settings


def test_home_is_temporary(tmp_path_factory):
    assert tmp_path_factory.getbasetemp() in Settings().downloads.parents


def test_outside_connect_blocked():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        with pytest.raises(RuntimeError, match="outside this computer"):
            sock.connect(("192.0.2.1", 9))


def test_outside_lookup_blocked():
    with pytest.raises(RuntimeError, match="outside this computer"):
        socket.getaddrinfo("192.0.2.1", 9)


def test_loopback_allowed():
    assert socket.getaddrinfo("127.0.0.1", 9)


def test_browser_blocked():
    with pytest.raises(RuntimeError, match="would have opened a browser"):
        webbrowser.open("http://127.0.0.1:9")


def test_browser_tab_blocked():
    with pytest.raises(RuntimeError, match="would have opened a browser"):
        webbrowser.open_new_tab("http://127.0.0.1:9")


def test_child_browser_is_noop():
    assert os.environ.get("BROWSER") in {"cmd /c rem %s", "true %s"}
