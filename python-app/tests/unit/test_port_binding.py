import socket

import pytest

from settings_helpers import make_settings, seeded_values
from sportsneurd.config import AppSettings
from sportsneurd.ports import NoFreePortError, bind_first_free_port


def _occupy(port: int) -> socket.socket:
    occupied = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    occupied.bind(("127.0.0.1", port))
    occupied.listen(1)
    return occupied


def _free_port_range(count: int) -> tuple[int, int]:
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.bind(("127.0.0.1", 0))
    start = probe.getsockname()[1]
    probe.close()
    return start, start + count - 1


def test_binds_first_free_port_in_range() -> None:
    start, end = _free_port_range(3)
    sock = bind_first_free_port("127.0.0.1", start, end)
    try:
        assert sock.getsockname()[1] == start
    finally:
        sock.close()


def test_skips_occupied_ports_and_binds_next_free_port() -> None:
    start, end = _free_port_range(3)
    occupied = _occupy(start)
    try:
        sock = bind_first_free_port("127.0.0.1", start, end)
        try:
            assert sock.getsockname()[1] == start + 1
        finally:
            sock.close()
    finally:
        occupied.close()


def test_rebinds_lowest_port_after_server_side_close() -> None:
    start, end = _free_port_range(2)
    listener = _occupy(start)
    client = socket.create_connection(("127.0.0.1", start))
    accepted, _ = listener.accept()
    accepted.close()
    client.close()
    listener.close()

    sock = bind_first_free_port("127.0.0.1", start, end)
    try:
        assert sock.getsockname()[1] == start
    finally:
        sock.close()


def test_range_end_is_inclusive() -> None:
    start, end = _free_port_range(2)
    first = _occupy(start)
    try:
        sock = bind_first_free_port("127.0.0.1", start, end)
        try:
            assert sock.getsockname()[1] == end
        finally:
            sock.close()
    finally:
        first.close()


def test_no_free_port_raises_clear_error() -> None:
    start, end = _free_port_range(2)
    held = [_occupy(start), _occupy(end)]
    try:
        with pytest.raises(NoFreePortError, match=f"{start}-{end}"):
            bind_first_free_port("127.0.0.1", start, end)
    finally:
        for sock in held:
            sock.close()


def test_port_settings_seeded_scan_range() -> None:
    settings = make_settings()
    assert settings.port_start == 8287
    assert settings.port_end == 8400


def test_port_settings_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SPORTSNEURD_PORT_START", "9000")
    monkeypatch.setenv("SPORTSNEURD_PORT_END", "9010")
    settings = AppSettings(
        _env_file=None, **seeded_values(exclude=["port_start", "port_end"])
    )
    assert (settings.port_start, settings.port_end) == (9000, 9010)


def test_port_end_below_start_is_rejected() -> None:
    with pytest.raises(ValueError):
        make_settings(port_start=9000, port_end=8999)
