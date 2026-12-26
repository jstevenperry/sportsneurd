"""Unit tests for the process-wide balldontlie request throttle."""

import threading

import httpx
import pytest

from sportsneurd.adapters.balldontlie import (
    REQUEST_INTERVAL_ENV_VAR,
    REQUEST_INTERVAL_SECONDS,
    BalldontlieClient,
    RequestThrottle,
    request_interval_for_sport,
    request_interval_from_env,
)


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []
        self._lock = threading.Lock()

    def time(self) -> float:
        with self._lock:
            return self.now

    def sleep(self, seconds: float) -> None:
        with self._lock:
            self.sleeps.append(seconds)
            self.now += seconds

    def advance(self, seconds: float) -> None:
        with self._lock:
            self.now += seconds


def make_throttle(clock: FakeClock, interval: float = 15.0) -> RequestThrottle:
    return RequestThrottle(interval, clock=clock.time, sleep=clock.sleep)


def test_first_request_is_not_delayed() -> None:
    clock = FakeClock()
    throttle = make_throttle(clock)

    throttle.wait()

    assert clock.sleeps == []


def test_back_to_back_request_waits_full_interval() -> None:
    clock = FakeClock()
    throttle = make_throttle(clock)

    throttle.wait()
    throttle.wait()

    assert clock.sleeps == [15.0]


def test_partial_elapsed_time_waits_only_remainder() -> None:
    clock = FakeClock()
    throttle = make_throttle(clock)

    throttle.wait()
    clock.advance(3.0)
    throttle.wait()

    assert clock.sleeps == [12.0]


def test_no_wait_when_interval_already_elapsed() -> None:
    clock = FakeClock()
    throttle = make_throttle(clock)

    throttle.wait()
    clock.advance(15.0)
    throttle.wait()

    assert clock.sleeps == []


def test_interval_is_configurable() -> None:
    clock = FakeClock()
    throttle = make_throttle(clock, interval=2.5)

    throttle.wait()
    throttle.wait()

    assert clock.sleeps == [2.5]


def test_concurrent_callers_are_serialized() -> None:
    clock = FakeClock()
    throttle = make_throttle(clock)
    release_times: list[float] = []
    times_lock = threading.Lock()

    def call() -> None:
        throttle.wait()
        with times_lock:
            release_times.append(clock.time())

    threads = [threading.Thread(target=call) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    ordered = sorted(release_times)
    assert len(ordered) == 5
    for earlier, later in zip(ordered, ordered[1:], strict=False):
        assert later - earlier >= 15.0


def test_client_requests_share_one_throttle() -> None:
    clock = FakeClock()
    throttle = make_throttle(clock)
    sent_at: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent_at.append(clock.time())
        return httpx.Response(200, json={"data": []})

    first_client = BalldontlieClient(
        api_token="token",
        throttle=throttle,
        base_url="https://example.test",
        transport=httpx.MockTransport(handler),
    )
    second_client = BalldontlieClient(
        api_token="token",
        throttle=throttle,
        base_url="https://example.test",
        transport=httpx.MockTransport(handler),
    )

    first_client.get("/nfl/v1/teams")
    second_client.get("/nfl/v1/games")
    first_client.get("/nfl/v1/games")

    assert len(sent_at) == 3
    for earlier, later in zip(sent_at, sent_at[1:], strict=False):
        assert later - earlier >= 15.0
    first_client.close()
    second_client.close()


def test_interval_defaults_when_env_var_unset() -> None:
    assert request_interval_from_env({}) == REQUEST_INTERVAL_SECONDS


def test_interval_defaults_when_env_var_blank() -> None:
    assert (
        request_interval_from_env({REQUEST_INTERVAL_ENV_VAR: "  "})
        == REQUEST_INTERVAL_SECONDS
    )


def test_interval_read_from_env_var() -> None:
    assert request_interval_from_env({REQUEST_INTERVAL_ENV_VAR: "4.5"}) == 4.5


@pytest.mark.parametrize("raw", ["abc", "0", "-3"])
def test_invalid_interval_rejected(raw: str) -> None:
    with pytest.raises(ValueError, match=REQUEST_INTERVAL_ENV_VAR):
        request_interval_from_env({REQUEST_INTERVAL_ENV_VAR: raw})


@pytest.mark.parametrize("sport", ["NBA", "nfl"])
def test_nba_and_nfl_interval_defaults_to_fifteen_seconds(sport: str) -> None:
    assert request_interval_for_sport(sport, {}) == REQUEST_INTERVAL_SECONDS


def test_ncaabb_interval_defaults_to_one_second() -> None:
    assert request_interval_for_sport("NCAABB", {}) == 1.0


def test_env_var_overrides_interval_for_every_sport() -> None:
    environ = {REQUEST_INTERVAL_ENV_VAR: "4.5"}

    assert request_interval_for_sport("NCAABB", environ) == 4.5
    assert request_interval_for_sport("NBA", environ) == 4.5


def test_client_interval_override_is_used_for_each_request() -> None:
    clock = FakeClock()
    throttle = make_throttle(clock)
    client = BalldontlieClient(
        api_token="token",
        throttle=throttle,
        base_url="https://example.test",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json={})),
        interval_seconds=1.0,
    )

    client.get("/ncaab/v1/teams")
    client.get("/ncaab/v1/games")

    assert clock.sleeps == [1.0]
    client.close()
