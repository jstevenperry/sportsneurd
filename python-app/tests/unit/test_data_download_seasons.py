"""Unit tests for multi-season and ALL balldontlie download runs."""

import logging
import threading
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from sportsneurd.adapters.balldontlie import RequestThrottle
from sportsneurd.application.data_download import DownloadService
from sportsneurd.domain.errors import ValidationError

TOKEN = "test-token-value"
TODAY = date(2025, 3, 1)


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0
        self._lock = threading.Lock()

    def time(self) -> float:
        with self._lock:
            return self.now

    def sleep(self, seconds: float) -> None:
        with self._lock:
            self.now += seconds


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


def games_body(*, season: int, team_abbr: str, team_id: int) -> dict[str, Any]:
    home = team(team_id, team_abbr)
    visitor = team(team_id + 100, "OPP")
    return {
        "data": [
            {
                "id": team_id * 10,
                "visitor_team": visitor,
                "home_team": home,
                "summary": None,
                "venue": None,
                "week": None,
                "date": "2008-09-07T17:00:00.000Z",
                "season": season,
                "postseason": False,
                "status": "STATUS_FINAL",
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
        ],
        "meta": {"per_page": 25},
    }


def empty_games_body() -> dict[str, Any]:
    return {"data": [], "meta": {"per_page": 25}}


def json_response(body: Any, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=body)


def make_service(
    tmp_path: Path,
    handler: Callable[[httpx.Request], httpx.Response],
    clock: FakeClock,
) -> DownloadService:
    throttle = RequestThrottle(15.0, clock=clock.time, sleep=clock.sleep)
    return DownloadService(
        resource_root=tmp_path,
        api_token=TOKEN,
        throttle=throttle,
        request_interval_for=lambda sport: 15.0,
        transport=httpx.MockTransport(handler),
        today=lambda: TODAY,
        clock=clock.time,
        sleep=clock.sleep,
    )


def season_handler(
    teams: list[str],
    season_bodies: dict[int, Callable[[str, int], dict[str, Any]]],
    calls: list[str],
) -> Callable[[httpx.Request], httpx.Response]:
    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.path.endswith("/teams"):
            return json_response(
                {"data": [team(i + 1, a) for i, a in enumerate(teams)]}
            )
        season = int(request.url.params.get_list("seasons[]")[0])
        team_id = int(request.url.params.get_list("team_ids[]")[0])
        abbreviation = teams[team_id - 1]
        return json_response(season_bodies[season](abbreviation, team_id))

    return handle


def wait_for_job(service: DownloadService, job_id: str) -> dict[str, object]:
    for _ in range(1000):
        snapshot = service.get(job_id).to_dict()
        if snapshot["state"] != "running":
            return snapshot
        threading.Event().wait(0.01)
    raise AssertionError("job did not finish")


def test_parse_seasons_accepts_comma_separated_years(tmp_path: Path) -> None:
    service = make_service(tmp_path, lambda r: json_response({}), FakeClock())

    assert service.parse_seasons("2008,2009") == [2008, 2009]
    assert service.parse_seasons("2008") == [2008]


@pytest.mark.parametrize(
    "raw",
    ["", "2008,", "2008,2008", "abc", "1899", "2101", "2008,ALL", "ALL,2008", "all"],
)
def test_parse_seasons_rejects_invalid_values(tmp_path: Path, raw: str) -> None:
    service = make_service(tmp_path, lambda r: json_response({}), FakeClock())

    with pytest.raises(ValidationError):
        service.parse_seasons(raw)


def test_parse_seasons_all_covers_2000_through_current_year(tmp_path: Path) -> None:
    service = make_service(tmp_path, lambda r: json_response({}), FakeClock())

    seasons = service.parse_seasons("ALL")

    assert seasons == list(range(2000, TODAY.year + 1))


def test_runs_each_season_in_order_and_writes_per_season_folders(
    tmp_path: Path,
) -> None:
    calls: list[str] = []
    handler = season_handler(
        ["BUF", "MIA"],
        {
            2008: lambda abr, tid: games_body(season=2008, team_abbr=abr, team_id=tid),
            2009: lambda abr, tid: games_body(season=2009, team_abbr=abr, team_id=tid),
        },
        calls,
    )
    service = make_service(tmp_path, handler, FakeClock())

    job = service.start_seasons("nfl", [2008, 2009])
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "succeeded"
    assert snapshot["seasons"] == [2008, 2009]
    data_dir = tmp_path / "NFL" / "data"
    for season in (2008, 2009):
        assert (data_dir / str(season) / "games_BUF.json").is_file()
        assert (data_dir / str(season) / "games_MIA.json").is_file()
    assert (data_dir / "teams.json").is_file()
    assert not (data_dir / "2008" / "teams.json").exists()
    teams_calls = [c for c in calls if "/teams" in c]
    assert len(teams_calls) == 1


def test_empty_season_response_writes_no_data_marker_and_succeeds(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="sportsneurd.application.data_download")
    calls: list[str] = []
    handler = season_handler(
        ["BUF"],
        {2008: lambda abr, tid: empty_games_body()},
        calls,
    )
    service = make_service(tmp_path, handler, FakeClock())

    job = service.start_seasons("nfl", [2008])
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "succeeded"
    assert snapshot["failedRequests"] == 0
    season_dir = tmp_path / "NFL" / "data" / "2008"
    assert not (season_dir / "games_BUF.json").exists()
    assert (season_dir / "NO_DATA").is_file()
    log_lines = (season_dir / "NO_DATA.log").read_text().splitlines()
    assert log_lines[0].endswith("All responses were empty, applying NO_DATA tag")
    assert any("download job" in line and "started" in line for line in log_lines[1:])


def test_empty_team_is_skipped_while_other_teams_write_data(tmp_path: Path) -> None:
    handler = season_handler(
        ["BUF", "EXP"],
        {
            2008: lambda abr, tid: (
                empty_games_body()
                if abr == "EXP"
                else games_body(season=2008, team_abbr=abr, team_id=tid)
            )
        },
        [],
    )
    service = make_service(tmp_path, handler, FakeClock())

    job = service.start_seasons("nfl", [2008])
    snapshot = wait_for_job(service, job.job_id)

    season_dir = tmp_path / "NFL" / "data" / "2008"
    assert snapshot["state"] == "succeeded"
    assert (season_dir / "games_BUF.json").is_file()
    assert not (season_dir / "games_EXP.json").exists()
    assert not (season_dir / "NO_DATA").exists()


def test_season_where_every_team_fails_does_not_write_no_data_marker(
    tmp_path: Path,
) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/teams"):
            return json_response({"data": [team(1, "BUF"), team(2, "MIA")]})
        raise httpx.ConnectError("connection refused")

    service = make_service(tmp_path, handle, FakeClock())

    job = service.start_seasons("nfl", [2008])
    snapshot = wait_for_job(service, job.job_id)

    season_dir = tmp_path / "NFL" / "data" / "2008"
    assert snapshot["failedRequests"] == 2
    assert not (season_dir / "NO_DATA").exists()


def test_season_with_no_data_marker_is_skipped_without_requests(
    tmp_path: Path,
) -> None:
    season_dir = tmp_path / "NFL" / "data" / "2008"
    season_dir.mkdir(parents=True)
    (season_dir / "NO_DATA").write_text("marker\n")
    calls: list[str] = []
    handler = season_handler(
        ["BUF"],
        {
            2008: lambda abr, tid: games_body(season=2008, team_abbr=abr, team_id=tid),
            2009: lambda abr, tid: games_body(season=2009, team_abbr=abr, team_id=tid),
        },
        calls,
    )
    service = make_service(tmp_path, handler, FakeClock())

    job = service.start_seasons("nfl", [2008, 2009])
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "succeeded"
    assert not any("seasons[]=2008" in c for c in calls)
    assert not (season_dir / "games_BUF.json").exists()
    assert (tmp_path / "NFL" / "data" / "2009" / "games_BUF.json").is_file()


def test_creates_season_folder_when_missing(tmp_path: Path) -> None:
    handler = season_handler(
        ["BUF"],
        {2012: lambda abr, tid: empty_games_body()},
        [],
    )
    service = make_service(tmp_path, handler, FakeClock())
    season_dir = tmp_path / "NFL" / "data" / "2012"
    assert not season_dir.exists()

    job = service.start_seasons("nfl", [2012])
    wait_for_job(service, job.job_id)

    assert season_dir.is_dir()


def test_failed_team_entry_includes_season(tmp_path: Path) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/teams"):
            return json_response({"data": [team(1, "BUF"), team(2, "MIA")]})
        season = int(request.url.params.get_list("seasons[]")[0])
        team_id = int(request.url.params.get_list("team_ids[]")[0])
        if season == 2009 and team_id == 2:
            return json_response({"error": "bad gateway"}, status=502)
        abbr = "BUF" if team_id == 1 else "MIA"
        return json_response(games_body(season=season, team_abbr=abbr, team_id=team_id))

    service = make_service(tmp_path, handle, FakeClock())

    job = service.start_seasons("nfl", [2008, 2009])
    snapshot = wait_for_job(service, job.job_id)

    assert snapshot["state"] == "completed_with_errors"
    assert snapshot["failedTeams"][0]["season"] == 2009
    assert snapshot["failedTeams"][0]["abbreviation"] == "MIA"


def test_to_dict_reports_seasons_list(tmp_path: Path) -> None:
    handler = season_handler(["BUF"], {2008: lambda a, t: empty_games_body()}, [])
    service = make_service(tmp_path, handler, FakeClock())

    job = service.start_seasons("nfl", [2008])
    wait_for_job(service, job.job_id)

    assert "season" not in job.to_dict()
    assert job.to_dict()["seasons"] == [2008]
