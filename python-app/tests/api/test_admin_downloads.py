"""API tests for the season download admin endpoints."""

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from sportsneurd.application.data_download import (
    ActiveDownloadJobError,
    DownloadJob,
    JobState,
    parse_seasons,
)
from sportsneurd.application.dependencies import ApplicationDependencies
from settings_helpers import make_settings
from sportsneurd.domain.errors import NotFoundError
from sportsneurd.main import create_app
from sportsneurd.sports.registry import SportRegistry


class StubDownloads:
    def __init__(self) -> None:
        self.job = DownloadJob(job_id="job-1", sport="NFL", seasons=[2008])
        self.active_job_id: str | None = None
        self.started: list[tuple[str, list[int]]] = []

    def parse_seasons(self, raw: str) -> list[int]:
        return parse_seasons(raw, date(2025, 3, 1))

    def start_seasons(self, sport: str, seasons: list[int]) -> DownloadJob:
        if self.active_job_id is not None:
            raise ActiveDownloadJobError(self.active_job_id)
        self.started.append((sport, seasons))
        return self.job

    def get(self, job_id: str) -> DownloadJob:
        if job_id != self.job.job_id:
            raise NotFoundError(f"download job {job_id} was not found")

        return self.job


def _client(tmp_path: Path, downloads: StubDownloads) -> TestClient:
    dependencies = ApplicationDependencies(
        registry=SportRegistry(()),
        training=SimpleNamespace(),
        models=SimpleNamespace(),
        batch=SimpleNamespace(),
        tournaments=SimpleNamespace(),
        evaluation=SimpleNamespace(),
        downloads=downloads,
    )
    settings = make_settings(resource_root=tmp_path)
    return TestClient(create_app(settings, dependencies))


def test_start_returns_202_with_job_body(tmp_path: Path) -> None:
    downloads = StubDownloads()
    client = _client(tmp_path, downloads)

    response = client.post(
        "/admin/downloads",
        params={"sport": "nfl", "season": 2008},
    )

    assert response.status_code == 202
    assert response.json() == {
        "jobId": "job-1",
        "state": "running",
        "sport": "NFL",
        "seasons": [2008],
        "filesWritten": 0,
        "failedRequests": 0,
        "failedTeams": [],
        "lastError": None,
        "elapsedSeconds": 0.0,
        "progress": {"current": 0, "total": 0},
    }
    assert downloads.started == [("nfl", [2008])]


def test_start_returns_409_with_active_job_id(tmp_path: Path) -> None:
    downloads = StubDownloads()
    downloads.active_job_id = "active-job"
    client = _client(tmp_path, downloads)

    response = client.post("/admin/downloads", params={"sport": "nfl", "season": 2008})

    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "conflict"
    assert body["details"] == {"activeJobId": "active-job"}
    assert downloads.started == []


@pytest.mark.parametrize(
    "params",
    [
        {"sport": "nfl/../x", "season": 2008},
        {"sport": "", "season": 2008},
        {"sport": "nfl", "season": "1899"},
        {"sport": "nfl", "season": "2101"},
        {"sport": "nfl", "season": "2008,"},
        {"sport": "nfl", "season": "2008,2008"},
        {"sport": "nfl", "season": "ALL,2008"},
        {"sport": "nfl", "season": "abc"},
        {"season": 2008},
    ],
)
def test_start_rejects_invalid_query(tmp_path: Path, params: dict) -> None:
    downloads = StubDownloads()
    client = _client(tmp_path, downloads)

    response = client.post("/admin/downloads", params=params)

    assert response.status_code in (400, 422)
    assert downloads.started == []


def test_get_returns_job_status(tmp_path: Path) -> None:
    downloads = StubDownloads()
    downloads.job.state = JobState.SUCCEEDED
    downloads.job.files_written = 3
    client = _client(tmp_path, downloads)

    response = client.get("/admin/downloads/job-1")

    assert response.status_code == 200
    body = response.json()
    assert body["jobId"] == "job-1"
    assert body["state"] == "succeeded"
    assert body["filesWritten"] == 3


def test_get_unknown_job_returns_404(tmp_path: Path) -> None:
    client = _client(tmp_path, StubDownloads())

    response = client.get("/admin/downloads/missing")

    assert response.status_code == 404
