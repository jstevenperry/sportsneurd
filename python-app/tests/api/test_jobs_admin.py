"""API tests for the read-only automatic jobs admin endpoint."""

from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI
from fastapi.testclient import TestClient

from sportsneurd.api.jobs_admin import create_jobs_router
from sportsneurd.application.daily_scheduler import DailyJob, SlotJob
from sportsneurd.application.job_history import JobHistory, JobOutcome, JobRun

CENTRAL = ZoneInfo("America/Chicago")
NOW = datetime(2027, 1, 1, 10, 0, tzinfo=CENTRAL)


def _client(tmp_path: Path, history: JobHistory) -> TestClient:
    jobs = [
        SlotJob("odds", (time(14, 0), time(6, 0)), lambda now: True),
        DailyJob("predictions-snapshot", time(12, 0), lambda now: True),
    ]
    app = FastAPI()
    app.include_router(create_jobs_router(jobs, history, clock=lambda: NOW))
    return TestClient(app)


def test_lists_each_job_with_schedule_next_run_and_last_run(tmp_path: Path) -> None:
    history = JobHistory(tmp_path / "history.json")
    started = NOW - timedelta(hours=4)
    history.record(
        "odds",
        JobRun(started, started + timedelta(seconds=30), JobOutcome.COMPLETED),
    )

    body = _client(tmp_path, history).get("/admin/jobs").json()

    odds, snapshot = body["jobs"]
    assert odds["name"] == "odds"
    assert odds["times"] == ["06:00", "14:00"]
    assert odds["nextRunAt"] == datetime(2027, 1, 1, 14, 0, tzinfo=CENTRAL).isoformat()
    assert odds["runningSince"] is None
    assert odds["runs"] == [
        {
            "startedAt": started.isoformat(),
            "finishedAt": (started + timedelta(seconds=30)).isoformat(),
            "durationSeconds": 30,
            "outcome": "completed",
            "error": None,
        }
    ]
    assert snapshot["times"] == ["12:00"]
    assert snapshot["runs"] == []


def test_shows_a_job_that_is_running_now(tmp_path: Path) -> None:
    history = JobHistory(tmp_path / "history.json")
    history.mark_running("predictions-snapshot", NOW - timedelta(minutes=2))

    snapshot = _client(tmp_path, history).get("/admin/jobs").json()["jobs"][1]

    assert snapshot["runningSince"] == (NOW - timedelta(minutes=2)).isoformat()


def test_endpoint_does_not_accept_changes(tmp_path: Path) -> None:
    client = _client(tmp_path, JobHistory(tmp_path / "history.json"))

    assert client.post("/admin/jobs").status_code == 405
