"""Unit tests for the scheduled season download run."""

from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from sportsneurd.application.data_download import ActiveDownloadJobError, JobState
from sportsneurd.application.download_scheduler import (
    SeasonDownloadRun,
    latest_season_year,
    season_download_jobs,
)

CENTRAL = ZoneInfo("America/Chicago")


def at(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=CENTRAL)


class FakeJob:
    def __init__(self, job_id: str, state: JobState) -> None:
        self.job_id = job_id
        self.state = state


class FakeDownloadService:
    def __init__(self) -> None:
        self.started: list[tuple[str, int]] = []
        self.busy = False
        self.outcome = JobState.SUCCEEDED
        self._jobs: dict[str, FakeJob] = {}

    def start(self, sport: str, season: int) -> FakeJob:
        if self.busy:
            raise ActiveDownloadJobError("manual-job")
        self.started.append((sport, season))
        job = FakeJob(f"job-{len(self.started)}", JobState.RUNNING)
        self._jobs[job.job_id] = job
        return job

    def get(self, job_id: str) -> FakeJob:
        job = self._jobs[job_id]
        job.state = self.outcome
        return job


def every_sport_at_2026(sport: str) -> int | None:
    return 2026


def make_run(
    service: FakeDownloadService, latest_season=every_sport_at_2026
) -> SeasonDownloadRun:
    return SeasonDownloadRun(
        service=service,  # type: ignore[arg-type]
        sports=["NBA", "NFL"],
        latest_season=latest_season,
        poll_seconds=0,
    )


def test_download_run_starts_each_sport_for_the_latest_season_in_order() -> None:
    service = FakeDownloadService()

    done = make_run(service)(at(2026, 12, 21, 6, 30))

    assert done is True
    assert service.started == [("NBA", 2026), ("NFL", 2026)]


def test_download_run_resumes_at_the_sport_that_found_a_busy_service() -> None:
    service = FakeDownloadService()
    run = make_run(service)

    service.busy = True
    assert run(at(2026, 12, 21, 6, 30)) is False
    assert service.started == []

    service.busy = False
    assert run(at(2026, 12, 21, 6, 45)) is True
    assert service.started == [("NBA", 2026), ("NFL", 2026)]


def test_download_run_counts_a_failed_job_as_done_for_the_day() -> None:
    service = FakeDownloadService()
    service.outcome = JobState.FAILED

    assert make_run(service)(at(2026, 12, 21, 6, 30)) is True
    assert service.started == [("NBA", 2026), ("NFL", 2026)]


def test_download_run_starts_again_on_the_next_day() -> None:
    service = FakeDownloadService()
    run = make_run(service)

    run(at(2026, 12, 21, 6, 30))
    run(at(2026, 12, 22, 6, 30))

    assert len(service.started) == 4


def test_download_run_uses_the_latest_season_folder_for_each_sport() -> None:
    service = FakeDownloadService()
    seasons = {"NBA": 2026, "NFL": 2025}

    make_run(service, latest_season=seasons.get)(at(2026, 12, 21, 6, 30))

    assert service.started == [("NBA", 2026), ("NFL", 2025)]


def test_download_run_skips_a_sport_with_no_season_data() -> None:
    service = FakeDownloadService()
    seasons = {"NFL": 2026}

    done = make_run(service, latest_season=seasons.get)(at(2026, 12, 21, 6, 30))

    assert done is True
    assert service.started == [("NFL", 2026)]


def test_latest_season_year_is_the_highest_numeric_season_folder(
    tmp_path: Path,
) -> None:
    data = tmp_path / "NBA" / "data"
    for name in ["2019", "2026", "2025", "odds"]:
        (data / name).mkdir(parents=True)
    (data / "teams.json").write_text("[]")

    assert latest_season_year(tmp_path, "NBA") == 2026


def test_latest_season_year_is_none_when_the_sport_has_no_seasons(
    tmp_path: Path,
) -> None:
    assert latest_season_year(tmp_path, "NFL") is None


def test_season_download_jobs_run_each_sport_at_its_own_time() -> None:
    jobs = season_download_jobs(
        service=FakeDownloadService(),  # type: ignore[arg-type]
        sports=lambda: ["NBA", "NFL", "NCAABB"],
        latest_season=every_sport_at_2026,
    )

    assert {job.name: job.at for job in jobs} == {
        "season-download-NFL": time(6, 30),
        "season-download-NBA": time(7, 0),
        "season-download-NCAABB": time(7, 30),
    }


def test_season_download_jobs_download_only_the_configured_sports() -> None:
    service = FakeDownloadService()
    jobs = season_download_jobs(
        service=service,  # type: ignore[arg-type]
        sports=lambda: ["NFL"],
        latest_season=every_sport_at_2026,
    )

    for job in jobs:
        job.run(at(2026, 12, 21, 7, 0))

    assert service.started == [("NFL", 2026)]
