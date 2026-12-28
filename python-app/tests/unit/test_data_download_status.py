"""Unit tests for download status registration and cancellation."""

import threading
import time
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import httpx

from sportsneurd.adapters.balldontlie import RequestThrottle
from sportsneurd.application.data_download import DownloadService
from sportsneurd.status import Outcome, RunType, StatusService

TOKEN = "test-token-value"
TODAY = date(2024, 1, 15)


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


def _team(team_id: int, abbreviation: str) -> dict[str, Any]:
    return {
        "id": team_id,
        "conference": "East",
        "division": "North",
        "location": "Testville",
        "name": "Team",
        "full_name": f"Testville Team {abbreviation}",
        "abbreviation": abbreviation,
    }


def _games_body(season: int, team_id: int, abbreviation: str) -> dict[str, Any]:
    home = _team(team_id, abbreviation)
    visitor = _team(team_id + 100, "OPP")
    game = {
        "id": team_id * 10,
        "updated_at": "2024-01-01T00:00:00Z",
        "visitor_team": visitor,
        "home_team": home,
        "summary": None,
        "venue": None,
        "week": None,
        "date": "2008-09-07T17:00:00.000Z",
        "season": season,
        "postseason": False,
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
    return {"data": [game], "meta": {"next_cursor": None, "per_page": 100}}


def _make_service(
    tmp_path: Path,
    handler: Callable[[httpx.Request], httpx.Response],
    clock: FakeClock,
    status: StatusService,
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
        status=status,
    )


def _wait_until_idle(service: DownloadService, job_id: str) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if service.get(job_id).to_dict()["state"] != "running":
            return
        time.sleep(0.01)
    raise AssertionError("job did not finish")


def _run_snapshot(status: StatusService, job_id: str) -> dict[str, object]:
    runs = [run.to_dict() for run in status.snapshot().runs]
    matches = [run for run in runs if run["correlationId"] == job_id]
    assert len(matches) == 1
    return matches[0]


def test_completed_job_registers_download_run_and_ends_completed(
    tmp_path: Path,
) -> None:
    clock = FakeClock()
    status = StatusService()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/teams"):
            return httpx.Response(200, json={"data": [_team(1, "BUF")]})
        return httpx.Response(200, json=_games_body(2008, 1, "BUF"))

    service = _make_service(tmp_path, handler, clock, status)
    job = service.start_seasons("NFL", [2008])
    _wait_until_idle(service, job.job_id)

    run = _run_snapshot(status, job.job_id)
    assert run["runType"] == RunType.DOWNLOAD.value
    assert run["sport"] == "NFL"
    assert run["requestBody"] == {"seasons": [2008]}
    assert run["state"] == "IDLE"
    assert run["outcome"] == Outcome.COMPLETED.value
    assert str(run["result"]).startswith("Finished.")


def test_stopped_job_ends_failed(tmp_path: Path) -> None:
    clock = FakeClock()
    status = StatusService()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "unauthorized"})

    service = _make_service(tmp_path, handler, clock, status)
    job = service.start_seasons("NFL", [2008])
    _wait_until_idle(service, job.job_id)

    run = _run_snapshot(status, job.job_id)
    assert run["outcome"] == Outcome.FAILED.value
    assert str(run["result"]).startswith("Stopped.")


def test_cancel_stops_job_before_next_request(tmp_path: Path) -> None:
    clock = FakeClock()
    status = StatusService()
    job_ready = threading.Event()
    holder: dict[str, str] = {}
    games_requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/teams"):
            return httpx.Response(
                200,
                json={"data": [_team(1, "BUF"), _team(2, "MIA")]},
            )
        games_requests.append(request.url.path)
        job_ready.wait(5)
        service.cancel(holder["jobId"])
        return httpx.Response(200, json=_games_body(2008, 1, "BUF"))

    service = _make_service(tmp_path, handler, clock, status)
    job = service.start_seasons("NFL", [2008])
    holder["jobId"] = job.job_id
    job_ready.set()
    _wait_until_idle(service, job.job_id)

    assert service.get(job.job_id).to_dict()["state"] == "cancelled"
    assert len(games_requests) == 1
    run = _run_snapshot(status, job.job_id)
    assert run["outcome"] == Outcome.CANCELLED.value
    assert str(run["result"]).startswith("Cancelled.")


def test_cancel_returns_false_when_job_is_not_active(tmp_path: Path) -> None:
    clock = FakeClock()
    status = StatusService()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [_team(1, "BUF")]})

    service = _make_service(tmp_path, handler, clock, status)
    job = service.start_seasons("NFL", [2008])
    _wait_until_idle(service, job.job_id)

    assert service.cancel(job.job_id) is False
    assert service.cancel("unknown-job") is False
