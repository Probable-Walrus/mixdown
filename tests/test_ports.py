import socket

import pytest

from mixdown import cli


@pytest.fixture
def free_ports(monkeypatch):
    probes = [socket.socket() for _ in range(2)]
    for probe in probes:
        probe.bind(("127.0.0.1", 0))
    ports = [probe.getsockname()[1] for probe in probes]
    for probe in probes:
        probe.close()
    monkeypatch.setattr(cli, "PORT", ports[0])
    monkeypatch.setattr(cli, "WEB_PORT", ports[1])
    return ports


def close(listeners):
    for listener in listeners:
        listener.close()


def test_loopback_only(free_ports):
    listeners = cli.claim_ports()
    try:
        assert {listener.getsockname()[0] for listener in listeners} <= {"127.0.0.1", "::1"}
        assert listeners[0].getsockname() == ("127.0.0.1", free_ports[0])
        assert ("127.0.0.1", free_ports[1]) in [listener.getsockname()[:2] for listener in listeners]
    finally:
        close(listeners)


def test_listening_before_server_runs(free_ports):
    listeners = cli.claim_ports()
    try:
        socket.create_connection(("127.0.0.1", free_ports[0]), timeout=1).close()
    finally:
        close(listeners)


def test_main_port_taken_is_an_error(free_ports):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", free_ports[0]))
        taken.listen()
        with pytest.raises(OSError):
            cli.claim_ports()


def test_web_port_taken_is_fine(free_ports):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", free_ports[1]))
        taken.listen()
        listeners = cli.claim_ports()
        try:
            held = [listener.getsockname()[1] for listener in listeners if listener.family == socket.AF_INET]
            assert held == [free_ports[0]]
        finally:
            close(listeners)
