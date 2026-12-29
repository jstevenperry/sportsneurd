"""Unit tests for the balldontlie season download job."""

import json
import logging
import threading
import time
import uuid
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from sportsneurd.adapters.balldontlie import RequestThrottle
from sportsneurd.application.data_download import (
    _NBA_RULES,
    RATE_LIMIT_MAX_ATTEMPTS,
    TRANSPORT_BACKOFF_SECONDS,
    ActiveDownloadJobError,
    DownloadService,
    MissingApiTokenError,
    _is_ncaabb_download_team,
    _validate_teams,
    format_elapsed,
)
from sportsneurd.domain.errors import NotFoundError, SportsneurdError

TOKEN = "test-token-value"
TODAY = date(2024, 1, 15)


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


class Recorder:
    def __init__(self) -> None:
        self.requests: list[tuple[float, httpx.Request]] = []

    def record(self, clock: FakeClock, request: httpx.Request) -> None:
        self.requests.append((clock.time(), request))

    def paths(self) -> list[str]:
        return [request.url.path for _, request in self.requests]


def team(team_id: int, abbreviation: str) -> dict[str, Any]:
    return {
        "id": team_id,
        "conference": "East",
        "division": "North",
        "location": "Testville",
        "name": "Team",
        "full_name": f"Testville Team {abbreviation}",
        "abbreviation": abbreviation,
    }


def game(
    *,
    game_id: int,
    season: int,
    postseason: bool,
    home: dict[str, Any],
    visitor: dict[str, Any],
) -> dict[str, Any]:
    return {
        "id": game_id,
        "updated_at": "2024-01-01T00:00:00Z",
        "visitor_team": visitor,
        "home_team": home,
        "summary": None,
        "venue": None,
        "week": None,
        "date": "2008-09-07T17:00:00.000Z",
        "season": season,
        "postseason": postseason,
        "status": "STATUS_FINAL",
        "status_state": "post",
        "home_team_score": 20,
        "visitor_team_score": 17,
        "q1": None,
        "q2": None,
        "q3": None,
        "q4": None,
        "ot": None,
        "home_team_q1": None,
        "home_team_q2": None,
        "home_team_q3": None,
        "home_team_q4": None,
        "home_team_ot": None,
        "visitor_team_q1": None,
        "visitor_team_q2": None,
        "visitor_team_q3": None,
        "visitor_team_q4": None,
        "visitor_team_ot": None,
    }


def teams_body(abbreviations: list[str]) -> dict[str, Any]:
    return {"data": [team(index + 1, abr) for index, abr in enumerate(abbreviations)]}


def games_body(
    *,
    season: int,
    postseason: bool,
    team_abbr: str,
    team_id: int,
) -> dict[str, Any]:
    home = team(team_id, team_abbr)
    visitor = team(team_id + 100, "OPP")
    return {
        "data": [
            game(
                game_id=team_id * 10,
                season=season,
                postseason=postseason,
                home=home,
                visitor=visitor,
            )
        ],
        "meta": {"next_cursor": None, "per_page": 100},
    }


def make_service(
    tmp_path: Path,
    handler: Callable[[httpx.Request], httpx.Response],
    clock: FakeClock,
    *,
    token: str | None = TOKEN,
) -> DownloadService:
    throttle = RequestThrottle(15.0, clock=clock.time, sleep=clock.sleep)
    return DownloadService(
        resource_root=tmp_path,
        api_token=token,
        throttle=throttle,
        request_interval_for=lambda sport: 15.0,
        transport=httpx.MockTransport(handler),
        today=lambda: TODAY,
        clock=clock.time,
        sleep=clock.sleep,
    )


def wait_for_job(service: DownloadService, job_id: str) -> dict[str, object]:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        snapshot = service.get(job_id).to_dict()
        if snapshot["state"] != "running":
            return snapshot
        time.sleep(0.01)
    raise AssertionError("job did not finish")


def json_response(body: Any, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=body)


def router(
    teams: Callable[[], httpx.Response],
    games: Callable[[httpx.Request], httpx.Response],
    recorder: Recorder,
    clock: FakeClock,
) -> Callable[[httpx.Request], httpx.Response]:
    def handle(request: httpx.Request) -> httpx.Response:
        recorder.record(clock, request)
        if request.url.path.endswith("/teams"):
            return teams()
        return games(request)

    return handle


def team_id_of(request: httpx.Request) -> int:
    return int(request.url.params.get_list("team_ids[]")[0])


def test_writes_teams_and_games_files(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()

    def games(request: httpx.Request) -> httpx.Response:
        team_id = team_id_of(request)
        abbr = {1: "BUF", 2: "MIA"}[team_id]
        return json_response(
            games_body(season=2008, postseason=False, team_abbr=abbr, team_id=team_id)
        )

    handler = router(
        lambda: json_response(teams_body(["BUF", "MIA"])),
        games,
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "succeeded"
    assert snapshot["failedRequests"] == 0
    assert snapshot["lastError"] is None
    teams_file = tmp_path / "NFL" / "data" / "teams.json"
    assert json.loads(teams_file.read_text())["data"][0]["abbreviation"] == "BUF"
    assert (tmp_path / "NFL" / "data" / "2008" / "games_BUF.json").is_file()
    assert (tmp_path / "NFL" / "data" / "2008" / "games_MIA.json").is_file()


def test_sends_token_and_bracketed_params(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()
    handler = router(
        lambda: json_response(teams_body(["BUF"])),
        lambda request: json_response(
            games_body(season=2008, postseason=False, team_abbr="BUF", team_id=1)
        ),
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nfl", 2008)
    wait_for_job(service, job.job_id)

    assert recorder.paths() == ["/nfl/v1/teams", "/nfl/v1/games"]
    _, games_request = recorder.requests[1]
    assert games_request.headers["Authorization"] == TOKEN
    assert games_request.url.params.get_list("seasons[]") == ["2008"]
    assert games_request.url.params.get_list("team_ids[]") == ["1"]


def test_throttles_every_request_including_teams(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()
    handler = router(
        lambda: json_response(teams_body(["BUF", "MIA"])),
        lambda request: json_response(
            games_body(
                season=2008,
                postseason=False,
                team_abbr={1: "BUF", 2: "MIA"}[team_id_of(request)],
                team_id=team_id_of(request),
            )
        ),
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nfl", 2008)
    wait_for_job(service, job.job_id)

    times = [when for when, _ in recorder.requests]
    assert len(times) == 3
    for earlier, later in zip(times, times[1:], strict=False):
        assert later - earlier >= 15.0


def test_gap_widens_to_rate_limited_interval_after_first_429(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()
    game_calls = {"count": 0}

    def games(request: httpx.Request) -> httpx.Response:
        game_calls["count"] += 1
        if game_calls["count"] == 1:
            return json_response({"error": "Too many requests"}, status=429)
        return json_response({"data": [], "meta": {"next_cursor": None}})

    handler = router(
        lambda: json_response(teams_body(["BUF", "MIA"])),
        games,
        recorder,
        clock,
    )
    service = DownloadService(
        resource_root=tmp_path,
        api_token=TOKEN,
        throttle=RequestThrottle(1.0, clock=clock.time, sleep=clock.sleep),
        transport=httpx.MockTransport(handler),
        today=lambda: TODAY,
        clock=clock.time,
        sleep=clock.sleep,
        request_interval_for=lambda sport: 1.0,
    )

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)

    times = [when for when, _ in recorder.requests]
    assert snapshot["state"] == "succeeded"
    assert len(times) == 4
    assert times[1] - times[0] == pytest.approx(1.0)
    assert times[3] - times[2] == pytest.approx(1.25)


def test_listed_status_on_games_stops_entire_run(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()

    def games(request: httpx.Request) -> httpx.Response:
        return json_response({"error": "Unauthorized"}, status=401)

    handler = router(
        lambda: json_response(teams_body(["BUF", "MIA", "NYJ"])),
        games,
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "failed"
    assert recorder.paths() == ["/nfl/v1/teams", "/nfl/v1/games"]
    assert "401" in str(snapshot["lastError"])
    assert "/nfl/v1/games" in str(snapshot["lastError"])
    assert not (tmp_path / "NFL" / "data" / "2008" / "games_BUF.json").exists()
    assert not (tmp_path / "NFL" / "data" / "2008" / "games_MIA.json").exists()


def test_rate_limited_request_is_retried_after_retry_after_header(
    tmp_path: Path,
) -> None:
    clock = FakeClock()
    recorder = Recorder()
    game_calls = {"count": 0}

    def games(request: httpx.Request) -> httpx.Response:
        game_calls["count"] += 1
        if game_calls["count"] == 1:
            return httpx.Response(
                429, headers={"Retry-After": "7"}, json={"error": "slow down"}
            )
        return json_response({"data": [], "meta": {"next_cursor": None}})

    handler = router(
        lambda: json_response(teams_body(["BUF"])),
        games,
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "succeeded"
    assert game_calls["count"] == 2
    assert 7.0 in clock.sleeps


def test_persistent_rate_limit_stops_after_bounded_retries(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()

    def games(request: httpx.Request) -> httpx.Response:
        return json_response({"error": "Too many requests"}, status=429)

    handler = router(
        lambda: json_response(teams_body(["BUF", "MIA"])),
        games,
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)

    games_calls = [path for path in recorder.paths() if path == "/nfl/v1/games"]
    assert snapshot["state"] == "failed"
    assert len(games_calls) == RATE_LIMIT_MAX_ATTEMPTS
    assert all(delay in clock.sleeps for delay in (0.5, 1.0, 2.0, 4.0))
    assert "429" in str(snapshot["lastError"])
    assert "/nfl/v1/games" in str(snapshot["lastError"])
    assert not (tmp_path / "NFL" / "data" / "2008" / "games_BUF.json").exists()


def test_transport_error_waits_before_retrying(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()
    game_calls = {"count": 0}

    def games(request: httpx.Request) -> httpx.Response:
        game_calls["count"] += 1
        if game_calls["count"] == 1:
            raise httpx.ConnectError("temporary DNS failure", request=request)
        return json_response({"data": [], "meta": {"next_cursor": None}})

    handler = router(
        lambda: json_response(teams_body(["BUF"])),
        games,
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "succeeded"
    assert game_calls["count"] == 2
    assert TRANSPORT_BACKOFF_SECONDS in clock.sleeps


def test_listed_status_on_teams_stops_before_any_games(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()
    handler = router(
        lambda: json_response({"error": "Unauthorized"}, status=401),
        lambda request: json_response(teams_body([])),
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "failed"
    assert recorder.paths() == ["/nfl/v1/teams"]
    assert "401" in str(snapshot["lastError"])


def test_transport_errors_retry_twice_then_continue(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()

    def games(request: httpx.Request) -> httpx.Response:
        if team_id_of(request) == 1:
            raise httpx.ConnectError("connection refused", request=request)
        return json_response(
            games_body(season=2008, postseason=False, team_abbr="MIA", team_id=2)
        )

    handler = router(
        lambda: json_response(teams_body(["BUF", "MIA"])),
        games,
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert recorder.paths() == [
        "/nfl/v1/teams",
        "/nfl/v1/games",
        "/nfl/v1/games",
        "/nfl/v1/games",
        "/nfl/v1/games",
    ]
    assert snapshot["state"] == "completed_with_errors"
    assert snapshot["failedRequests"] == 1
    assert not (tmp_path / "NFL" / "data" / "2008" / "games_BUF.json").exists()
    assert (tmp_path / "NFL" / "data" / "2008" / "games_MIA.json").is_file()


def test_failed_games_request_log_identifies_team_and_query(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    clock = FakeClock()
    recorder = Recorder()

    def games(request: httpx.Request) -> httpx.Response:
        if team_id_of(request) == 1:
            raise httpx.ConnectError("connection refused", request=request)
        return json_response(
            games_body(season=2008, postseason=False, team_abbr="MIA", team_id=2)
        )

    handler = router(
        lambda: json_response(teams_body(["BUF", "MIA"])),
        games,
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)
    caplog.set_level(logging.INFO, logger="sportsneurd.application.data_download")

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)

    failure_lines = [
        record.getMessage()
        for record in caplog.records
        if "failed" in record.getMessage() and "/nfl/v1/games" in record.getMessage()
    ]
    assert failure_lines
    for line in failure_lines:
        assert "team_id=1" in line
        assert "abbreviation=BUF" in line
        assert "seasons[]=2008" in line
    assert "abbreviation=BUF" in snapshot["lastError"]


def test_unlisted_status_retries_then_succeeds(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()
    attempts = {"count": 0}

    def games(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] <= 2:
            return json_response({"error": "bad gateway"}, status=502)
        return json_response(
            games_body(season=2008, postseason=False, team_abbr="BUF", team_id=1)
        )

    handler = router(
        lambda: json_response(teams_body(["BUF"])),
        games,
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "succeeded"
    assert snapshot["failedRequests"] == 0
    assert (tmp_path / "NFL" / "data" / "2008" / "games_BUF.json").is_file()


def test_validation_failure_stops_job_and_writes_nothing_for_team(
    tmp_path: Path,
) -> None:
    clock = FakeClock()
    recorder = Recorder()

    def games(request: httpx.Request) -> httpx.Response:
        team_id = team_id_of(request)
        if team_id == 1:
            return json_response(
                games_body(season=2007, postseason=False, team_abbr="BUF", team_id=1)
            )
        return json_response(
            games_body(season=2008, postseason=False, team_abbr="MIA", team_id=2)
        )

    handler = router(
        lambda: json_response(teams_body(["BUF", "MIA"])),
        games,
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "failed"
    assert recorder.paths() == ["/nfl/v1/teams", "/nfl/v1/games"]
    assert "BUF" in str(snapshot["lastError"])
    assert not (tmp_path / "NFL" / "data" / "2008" / "games_BUF.json").exists()
    assert not (tmp_path / "NFL" / "data" / "2008" / "games_MIA.json").exists()


def nba_team(team_id: int, abbreviation: str) -> dict[str, Any]:
    return {
        "id": team_id,
        "conference": "East",
        "division": "Atlantic",
        "city": "Testville",
        "name": "Team",
        "full_name": f"Testville Team {abbreviation}",
        "abbreviation": abbreviation,
    }


def nba_game(
    *,
    game_id: int,
    season: int,
    postseason: bool,
    home: dict[str, Any],
    visitor: dict[str, Any],
) -> dict[str, Any]:
    quarters = {
        f"{side}_{name}": None
        for side in ("home", "visitor")
        for name in ("q1", "q2", "q3", "q4", "ot1", "ot2", "ot3")
    }
    return {
        "id": game_id,
        "date": "2008-10-29T00:00:00.000Z",
        "datetime": "2008-10-29T00:00:00.000Z",
        "season": season,
        "postseason": postseason,
        "status": "Final",
        "status_state": "post",
        "home_team": home,
        "visitor_team": visitor,
        "home_team_score": 100,
        "visitor_team_score": 90,
        **quarters,
    }


def nba_games_body(
    *,
    season: int,
    team_abbr: str,
    team_id: int,
    next_cursor: int | None = None,
) -> dict[str, Any]:
    home = nba_team(team_id, team_abbr)
    visitor = nba_team(team_id + 100, "OPP")
    return {
        "data": [
            nba_game(
                game_id=team_id * 10,
                season=season,
                postseason=False,
                home=home,
                visitor=visitor,
            )
        ],
        "meta": {"next_cursor": next_cursor, "per_page": 100},
    }


def test_nba_keeps_every_team_and_requests_full_season(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()
    teams = {
        "data": [
            nba_team(1, "ATL"),
            nba_team(2, "BOS"),
            nba_team(2852, "SEA"),
        ]
    }

    def games(request: httpx.Request) -> httpx.Response:
        team_id = team_id_of(request)
        abbr = {1: "ATL", 2: "BOS", 2852: "SEA"}[team_id]
        return json_response(
            nba_games_body(season=2008, team_abbr=abbr, team_id=team_id)
        )

    handler = router(lambda: json_response(teams), games, recorder, clock)
    service = make_service(tmp_path, handler, clock)

    job = service.start("nba", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "succeeded"
    assert recorder.paths() == [
        "/nba/v1/teams",
        "/nba/v1/games",
        "/nba/v1/games",
        "/nba/v1/games",
    ]
    teams_file = tmp_path / "NBA" / "data" / "teams.json"
    kept = json.loads(teams_file.read_text())["data"]
    assert [entry["id"] for entry in kept] == [1, 2, 2852]
    _, games_request = recorder.requests[1]
    assert games_request.url.params.get_list("per_page") == ["100"]

    assert (tmp_path / "NBA" / "data" / "2008" / "games_BOS.json").is_file()
    assert (tmp_path / "NBA" / "data" / "2008" / "games_SEA.json").is_file()


def test_nba_follows_next_cursor_and_writes_all_pages(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()

    def games(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("cursor") == "25":
            second = nba_games_body(season=2008, team_abbr="ATL", team_id=1)
            second["data"][0]["id"] = 999
            return json_response(second)
        return json_response(
            nba_games_body(season=2008, team_abbr="ATL", team_id=1, next_cursor=25)
        )

    handler = router(
        lambda: json_response({"data": [nba_team(1, "ATL")]}),
        games,
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nba", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "succeeded"
    games_requests = [
        req for _, req in recorder.requests if req.url.path == "/nba/v1/games"
    ]
    assert len(games_requests) == 2
    assert games_requests[0].url.params.get_list("cursor") == []
    assert games_requests[1].url.params.get_list("cursor") == ["25"]
    assert games_requests[1].url.params.get_list("per_page") == ["100"]
    written = json.loads(
        (tmp_path / "NBA" / "data" / "2008" / "games_ATL.json").read_text()
    )
    assert [game["id"] for game in written["data"]] == [10, 999]
    assert written["meta"]["next_cursor"] is None


def test_nba_logs_each_follow_up_page_with_cursor(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    clock = FakeClock()
    recorder = Recorder()

    def games(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("cursor") == "25":
            return json_response(
                nba_games_body(season=2008, team_abbr="ATL", team_id=1)
            )
        return json_response(
            nba_games_body(season=2008, team_abbr="ATL", team_id=1, next_cursor=25)
        )

    handler = router(
        lambda: json_response({"data": [nba_team(1, "ATL")]}),
        games,
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)
    caplog.set_level(logging.INFO, logger="sportsneurd.application.data_download")

    job = service.start("nba", 2008)
    wait_for_job(service, job.job_id)

    assert "fetching page season=2008 abbreviation=ATL cursor=25" in caplog.text
    assert "cursor=None" not in caplog.text


def test_nba_repeated_next_cursor_fails_without_writing_file(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()
    handler = router(
        lambda: json_response({"data": [nba_team(1, "ATL")]}),
        lambda request: json_response(
            nba_games_body(season=2008, team_abbr="ATL", team_id=1, next_cursor=25)
        ),
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nba", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "failed"
    assert "ATL" in str(snapshot["lastError"])
    assert not (tmp_path / "NBA" / "data" / "2008" / "games_ATL.json").exists()


def test_nba_keeps_postseason_flagged_game_in_regular_season(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()
    home = nba_team(1, "CHA")
    visitor = nba_team(101, "OPP")
    flagged = nba_game(
        game_id=900, season=2000, postseason=True, home=home, visitor=visitor
    )
    regular = nba_game(
        game_id=901, season=2000, postseason=False, home=home, visitor=visitor
    )
    body = {"data": [flagged, regular], "meta": {"next_cursor": None, "per_page": 100}}
    handler = router(
        lambda: json_response({"data": [nba_team(1, "CHA")]}),
        lambda request: json_response(body),
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nba", 2000)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "succeeded"
    written = json.loads(
        (tmp_path / "NBA" / "data" / "2000" / "games_CHA.json").read_text()
    )
    assert [game["id"] for game in written["data"]] == [900, 901]


def test_nba_team_requires_city_not_location(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()
    located = nba_team(1, "ATL")
    del located["city"]
    located["location"] = "Testville"
    handler = router(
        lambda: json_response({"data": [located]}),
        lambda request: json_response(
            nba_games_body(season=2008, team_abbr="ATL", team_id=1)
        ),
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nba", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "failed"
    assert not (tmp_path / "NBA" / "data" / "teams.json").exists()


def test_nba_game_without_nfl_only_fields_is_accepted(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()
    handler = router(
        lambda: json_response({"data": [nba_team(1, "ATL")]}),
        lambda request: json_response(
            nba_games_body(season=2008, team_abbr="ATL", team_id=1)
        ),
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nba", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "succeeded"
    assert (tmp_path / "NBA" / "data" / "2008" / "games_ATL.json").is_file()


def test_game_must_include_requested_team(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()
    handler = router(
        lambda: json_response(teams_body(["BUF"])),
        lambda request: json_response(
            games_body(season=2008, postseason=False, team_abbr="XXX", team_id=1)
        ),
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "failed"
    assert not (tmp_path / "NFL" / "data" / "2008" / "games_BUF.json").exists()


def test_teams_file_is_renamed_only_after_validation(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()
    data_dir = tmp_path / "NFL" / "data"
    data_dir.mkdir(parents=True)
    existing = data_dir / "teams.json"
    existing.write_text('{"data": [], "old": true}')

    invalid_teams = {"data": [{"id": 1, "abbreviation": "BUF"}]}
    handler = router(
        lambda: json_response(invalid_teams),
        lambda request: json_response({}),
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "failed"
    assert existing.read_text() == '{"data": [], "old": true}'
    assert not (data_dir / "teams.json.20240115").exists()


def test_existing_teams_file_is_replaced_by_current_response(
    tmp_path: Path,
) -> None:
    clock = FakeClock()
    recorder = Recorder()
    data_dir = tmp_path / "NFL" / "data"
    data_dir.mkdir(parents=True)
    existing = data_dir / "teams.json"
    existing.write_text(json.dumps(teams_body(["NYJ"])))
    handler = router(
        lambda: json_response(teams_body(["BUF"])),
        lambda request: json_response(
            games_body(season=2008, postseason=False, team_abbr="BUF", team_id=1)
        ),
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "succeeded"
    assert json.loads(existing.read_text()) == teams_body(["BUF"])
    assert not list(data_dir.glob("teams.json.*"))


def test_second_job_is_rejected_while_first_runs(tmp_path: Path) -> None:
    clock = FakeClock()
    release = threading.Event()
    entered = threading.Event()

    def teams() -> httpx.Response:
        entered.set()
        release.wait(timeout=10)
        return json_response(teams_body(["BUF"]))

    handler = router(
        teams,
        lambda request: json_response(
            games_body(season=2008, postseason=False, team_abbr="BUF", team_id=1)
        ),
        Recorder(),
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    first = service.start("nfl", 2008)
    assert entered.wait(timeout=10)
    with pytest.raises(ActiveDownloadJobError) as conflict:
        service.start("nfl", 2008)
    assert conflict.value.active_job_id == first.job_id

    release.set()
    wait_for_job(service, first.job_id)


def test_missing_token_is_rejected(tmp_path: Path) -> None:
    clock = FakeClock()
    handler = router(
        lambda: json_response(teams_body(["BUF"])),
        lambda request: json_response({}),
        Recorder(),
        clock,
    )
    service = make_service(tmp_path, handler, clock, token=None)

    with pytest.raises(MissingApiTokenError):
        service.start("nfl", 2008)


def test_invalid_sport_is_rejected(tmp_path: Path) -> None:
    clock = FakeClock()
    handler = router(
        lambda: json_response(teams_body(["BUF"])),
        lambda request: json_response({}),
        Recorder(),
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    with pytest.raises(SportsneurdError):
        service.start("nfl/../x", 2008)


def test_unknown_job_lookup_raises_not_found(tmp_path: Path) -> None:
    clock = FakeClock()
    handler = router(
        lambda: json_response(teams_body(["BUF"])),
        lambda request: json_response({}),
        Recorder(),
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    with pytest.raises(NotFoundError):
        service.get("no-such-job")


def test_teams_with_shared_abbreviation_are_all_kept() -> None:
    body = {"data": [nba_team(30, "WAS"), nba_team(42, "WAS")]}

    teams = _validate_teams(body, _NBA_RULES)

    assert teams == [(30, "WAS"), (42, "WAS")]


@pytest.mark.parametrize(
    "teams_response",
    [
        lambda: json_response({"data": []}),
        lambda: json_response({"data": [team(1, "BUF"), team(1, "NYJ")]}),
        lambda: json_response({"data": [team(1, "B-UF")]}),
        lambda: json_response([]),
        lambda: httpx.Response(200, text="<html>not json</html>"),
        lambda: json_response({"data": [{"id": 1, "abbreviation": "BUF"}]}),
        lambda: json_response(
            {
                "data": [
                    {
                        "id": "1",
                        "abbreviation": "BUF",
                        "conference": "E",
                        "division": "N",
                        "location": "L",
                        "name": "N",
                        "full_name": "F",
                    }
                ]
            }
        ),
        lambda: json_response({"data": ["BUF"]}),
    ],
    ids=[
        "empty-data",
        "duplicate-id",
        "abbreviation-with-punctuation",
        "not-an-object",
        "not-json",
        "missing-team-fields",
        "id-as-string",
        "item-not-object",
    ],
)
def test_invalid_teams_response_stops_job_before_any_games(
    tmp_path: Path, teams_response: Callable[[], httpx.Response]
) -> None:
    clock = FakeClock()
    recorder = Recorder()
    handler = router(
        teams_response,
        lambda request: json_response(
            games_body(season=2008, postseason=False, team_abbr="BUF", team_id=1)
        ),
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "failed"
    assert snapshot["filesWritten"] == 0
    assert recorder.paths() == ["/nfl/v1/teams"]
    assert not (tmp_path / "NFL" / "data" / "teams.json").exists()


def test_games_response_that_is_not_json_stops_job(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()
    handler = router(
        lambda: json_response(teams_body(["BUF", "NYJ"])),
        lambda request: httpx.Response(200, text="garbage"),
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "failed"
    assert recorder.paths().count("/nfl/v1/games") == 1


def test_unexpected_exception_marks_job_failed(tmp_path: Path) -> None:
    clock = FakeClock()

    def teams() -> httpx.Response:
        raise RuntimeError("boom")

    handler = router(
        teams,
        lambda request: json_response({}),
        Recorder(),
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "failed"
    assert snapshot["lastError"] == "unexpected error: RuntimeError"


def test_teams_transport_failure_stops_job_after_retries(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()

    def teams() -> httpx.Response:
        raise httpx.ConnectError("refused")

    handler = router(
        teams,
        lambda request: json_response({}),
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "failed"
    assert recorder.paths() == ["/nfl/v1/teams"] * 3


@pytest.mark.parametrize(
    "games_response",
    [
        lambda: json_response({"meta": {}}),
        lambda: json_response({"data": []}),
        lambda: json_response({"data": ["not-a-game"], "meta": {}}),
    ],
    ids=["data-missing", "meta-missing", "game-not-object"],
)
def test_invalid_games_structure_stops_job(
    tmp_path: Path, games_response: Callable[[], httpx.Response]
) -> None:
    clock = FakeClock()
    recorder = Recorder()
    handler = router(
        lambda: json_response(teams_body(["BUF", "NYJ"])),
        lambda request: games_response(),
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "failed"
    assert snapshot["filesWritten"] == 1
    assert recorder.paths().count("/nfl/v1/games") == 1


def test_job_id_is_canonical_uuid(tmp_path: Path) -> None:
    clock = FakeClock()
    service = make_service(
        tmp_path, lambda request: json_response({}, status=500), clock
    )

    job = service.start("nfl", 2008)
    wait_for_job(service, job.job_id)

    assert str(uuid.UUID(job.job_id)) == job.job_id


def test_status_reports_elapsed_seconds_and_freezes_at_finish(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    clock = FakeClock()

    def handler(request: httpx.Request) -> httpx.Response:
        clock.sleep(5.0)
        return json_response({}, status=500)

    service = make_service(tmp_path, handler, clock)
    caplog.set_level(logging.INFO, logger="sportsneurd.application.data_download")

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)
    clock.sleep(100.0)
    later = service.get(job.job_id).to_dict()

    assert snapshot["elapsedSeconds"] == 5.0
    assert later["elapsedSeconds"] == 5.0
    assert "elapsed=00:00:05" in caplog.text


def test_format_elapsed_renders_hours_minutes_seconds() -> None:
    assert format_elapsed(0.0) == "00:00:00"
    assert format_elapsed(59.4) == "00:00:59"
    assert format_elapsed(3725.0) == "01:02:05"
    assert format_elapsed(90000.2) == "25:00:00"


def test_failed_teams_lists_each_team_needing_manual_download(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    clock = FakeClock()
    recorder = Recorder()

    def games(request: httpx.Request) -> httpx.Response:
        if team_id_of(request) in (1, 3):
            raise httpx.ConnectError("connection refused", request=request)
        return json_response(
            games_body(season=2008, postseason=False, team_abbr="MIA", team_id=2)
        )

    handler = router(
        lambda: json_response(teams_body(["BUF", "MIA", "NYJ"])),
        games,
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)
    caplog.set_level(logging.INFO, logger="sportsneurd.application.data_download")

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert [entry["teamId"] for entry in snapshot["failedTeams"]] == [1, 3]
    assert [entry["abbreviation"] for entry in snapshot["failedTeams"]] == [
        "BUF",
        "NYJ",
    ]
    assert "ConnectError" in snapshot["failedTeams"][0]["error"]
    assert "failed_teams=2008:BUF,2008:NYJ" in caplog.text


def test_existing_games_file_is_archived_before_overwrite(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()
    season_dir = tmp_path / "NFL" / "data" / "2008"
    season_dir.mkdir(parents=True)
    (season_dir / "games_BUF.json").write_text('{"data": [], "old": true}')
    handler = router(
        lambda: json_response(teams_body(["BUF"])),
        lambda request: json_response(
            games_body(season=2008, postseason=False, team_abbr="BUF", team_id=1)
        ),
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nfl", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "succeeded"
    archived = season_dir / "archive" / "games_BUF.json.20240115"
    assert archived.read_text() == '{"data": [], "old": true}'
    current = json.loads((season_dir / "games_BUF.json").read_text())
    assert current["data"][0]["home_team"]["abbreviation"] == "BUF"


def test_games_file_without_existing_copy_is_not_archived(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()
    handler = router(
        lambda: json_response(teams_body(["BUF"])),
        lambda request: json_response(
            games_body(season=2008, postseason=False, team_abbr="BUF", team_id=1)
        ),
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("nfl", 2008)
    wait_for_job(service, job.job_id)

    assert not (tmp_path / "NFL" / "data" / "2008" / "archive").exists()


def ncaabb_team(
    team_id: int, abbreviation: str | None, conference_id: int | None = 1
) -> dict[str, Any]:
    return {
        "id": team_id,
        "conference_id": conference_id,
        "name": "Blue Devils",
        "full_name": f"College {team_id} Blue Devils",
        "college": f"College {team_id}",
        "abbreviation": abbreviation,
    }


def ncaabb_games_body(season: int, team_abbr: str, team_id: int) -> dict[str, Any]:
    home = ncaabb_team(team_id, team_abbr)
    visitor = ncaabb_team(team_id + 100, "OPP")
    return {
        "data": [
            {
                "id": team_id * 10,
                "date": "2008-11-11T00:00:00.000Z",
                "season": season,
                "status": "post",
                "status_state": "final",
                "period": 0,
                "home_team": home,
                "visitor_team": visitor,
                "home_score": 80,
                "away_score": 49,
                "home_score_h1": 46,
                "away_score_h1": 22,
                "home_score_h2": 34,
                "away_score_h2": 27,
                "home_score_ot": None,
                "away_score_ot": None,
                "home_ot_scores": None,
                "away_ot_scores": None,
            }
        ],
        "meta": {"next_cursor": None, "per_page": 100},
    }


@pytest.mark.parametrize("abbreviation", ["TA&M", "W&M", "M-OH", "L-MD", "DUKE"])
def test_ncaabb_team_filter_keeps_conference_teams_with_ampersand_or_hyphen(
    abbreviation: str,
) -> None:
    assert _is_ncaabb_download_team(ncaabb_team(1, abbreviation))


@pytest.mark.parametrize("abbreviation", ["M OH", "", None])
def test_ncaabb_team_filter_drops_unusable_abbreviations(abbreviation: str | None) -> None:
    assert not _is_ncaabb_download_team(ncaabb_team(1, abbreviation))


def test_ncaabb_download_keeps_only_conference_teams_with_clean_abbreviations(
    tmp_path: Path,
) -> None:
    clock = FakeClock()
    recorder = Recorder()
    raw_teams = [
        ncaabb_team(1, "DUKE"),
        ncaabb_team(2, "UNC"),
        ncaabb_team(3, "NOCONF", conference_id=None),
        ncaabb_team(4, None),
        ncaabb_team(5, "M OH"),
    ]
    abbreviations = {1: "DUKE", 2: "UNC"}

    def games(request: httpx.Request) -> httpx.Response:
        team_id = team_id_of(request)
        body = ncaabb_games_body(
            season=2008, team_abbr=abbreviations[team_id], team_id=team_id
        )
        other = 3 - team_id
        body["data"][0]["visitor_team"] = ncaabb_team(other, abbreviations[other])
        return json_response(body)

    handler = router(
        lambda: json_response({"data": raw_teams}),
        games,
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("ncaabb", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "succeeded"
    written = json.loads((tmp_path / "NCAABB" / "data" / "teams.json").read_text())
    assert [entry["abbreviation"] for entry in written["data"]] == ["DUKE", "UNC"]
    requested = [
        team_id_of(request)
        for _, request in recorder.requests
        if request.url.path.endswith("/games")
    ]
    assert requested == [1, 2]
    assert (tmp_path / "NCAABB" / "data" / "2008" / "games_DUKE.json").is_file()
    assert (tmp_path / "NCAABB" / "data" / "2008" / "games_UNC.json").is_file()


def test_ncaabb_uses_ncaab_endpoints_and_page_size(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()
    handler = router(
        lambda: json_response({"data": [ncaabb_team(1, "DUKE")]}),
        lambda request: json_response(
            ncaabb_games_body(season=2008, team_abbr="DUKE", team_id=1)
        ),
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("ncaabb", 2008)
    wait_for_job(service, job.job_id)

    assert recorder.paths() == ["/ncaab/v1/teams", "/ncaab/v1/games"]
    _, games_request = recorder.requests[1]
    assert games_request.url.params.get_list("per_page") == ["100"]
    assert games_request.url.params.get_list("seasons[]") == ["2008"]


def test_ncaabb_game_against_null_abbreviation_opponent_is_kept(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()
    games_body = ncaabb_games_body(season=2008, team_abbr="JAX", team_id=1)
    games_body["data"][0]["visitor_team"]["abbreviation"] = None
    handler = router(
        lambda: json_response({"data": [ncaabb_team(1, "JAX")]}),
        lambda request: json_response(games_body),
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("ncaabb", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "succeeded"


def test_ncaabb_keeps_games_against_teams_outside_download_list(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()
    games_body = ncaabb_games_body(season=2008, team_abbr="DUKE", team_id=1)
    games_body["data"][0]["visitor_team"] = ncaabb_team(500, "OPP")
    handler = router(
        lambda: json_response({"data": [ncaabb_team(1, "DUKE")]}),
        lambda request: json_response(games_body),
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("ncaabb", 2008)
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "succeeded"
    written = json.loads(
        (tmp_path / "NCAABB" / "data" / "2008" / "games_DUKE.json").read_text()
    )
    assert [game["id"] for game in written["data"]] == [10]


def test_ncaabb_requests_are_spaced_by_configured_interval(tmp_path: Path) -> None:
    clock = FakeClock()
    recorder = Recorder()
    abbreviations = {1: "DUKE", 2: "UNC"}
    handler = router(
        lambda: json_response(
            {"data": [ncaabb_team(1, "DUKE"), ncaabb_team(2, "UNC")]}
        ),
        lambda request: json_response(
            ncaabb_games_body(
                season=2008,
                team_abbr=abbreviations[team_id_of(request)],
                team_id=team_id_of(request),
            )
        ),
        recorder,
        clock,
    )
    service = make_service(tmp_path, handler, clock)

    job = service.start("ncaabb", 2008)
    wait_for_job(service, job.job_id)

    assert len(recorder.requests) == 3
    assert clock.sleeps == [15.0, 15.0]
