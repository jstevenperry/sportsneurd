"""The scheduled daily season downloads, one sport per job, for the current season."""

import logging
import time
from collections.abc import Callable, Sequence
from datetime import date, datetime
from datetime import time as clock_time
from pathlib import Path
from typing import Protocol

from sportsneurd.application.daily_scheduler import DailyJob
from sportsneurd.application.data_download import ActiveDownloadJobError, JobState

logger = logging.getLogger(__name__)

DOWNLOAD_RUN_TIMES: dict[str, clock_time] = {
    "NFL": clock_time(6, 30),
    "NBA": clock_time(7, 0),
    "NCAABB": clock_time(7, 30),
}
POLL_SECONDS = 5.0


def latest_season_year(resource_root: Path, sport: str) -> int | None:
    """Return the highest season folder under ``<sport>/data``, or None if none."""
    data_dir = resource_root / sport.upper() / "data"
    if not data_dir.is_dir():
        return None
    years = [int(entry.name) for entry in data_dir.iterdir() if entry.name.isdigit()]
    return max(years, default=None)


class _Job(Protocol):
    job_id: str


class DownloadStarter(Protocol):
    def start(self, sport: str, season: int) -> _Job: ...

    def get(self, job_id: str) -> _Job: ...


class SeasonDownloadRun:
    """Downloads the latest season for each sport, waiting for each job to finish.

    A sport with no season folder is skipped. A job that ends in any state counts
    as done for the day. If another download job is already active, the run stops
    and resumes at the same sport on the next attempt.
    """

    def __init__(
        self,
        *,
        service: DownloadStarter,
        sports: Sequence[str] | Callable[[], Sequence[str]],
        latest_season: Callable[[str], int | None],
        poll_seconds: float = POLL_SECONDS,
    ) -> None:
        self._service = service
        self._sports = sports if callable(sports) else (lambda: tuple(sports))
        self._latest_season = latest_season
        self._poll_seconds = poll_seconds
        self._day: date | None = None
        self._pending: list[str] = []

    def __call__(self, now: datetime) -> bool:
        if self._day != now.date():
            self._day = now.date()
            self._pending = list(self._sports())
        while self._pending:
            sport = self._pending[0]
            season = self._latest_season(sport)
            if season is None:
                logger.warning(
                    "scheduled download skipped sport=%s: no season data", sport
                )
                self._pending.pop(0)
                continue
            try:
                job = self._service.start(sport, season)
            except ActiveDownloadJobError as error:
                logger.info(
                    "scheduled download waiting for job %s", error.active_job_id
                )
                return False
            self._wait(job.job_id)
            logger.info("scheduled download finished sport=%s season=%s", sport, season)
            self._pending.pop(0)
        return True

    def _wait(self, job_id: str) -> None:
        while self._service.get(job_id).state is JobState.RUNNING:
            time.sleep(self._poll_seconds)


def season_download_jobs(
    *,
    service: DownloadStarter,
    sports: Callable[[], Sequence[str]],
    latest_season: Callable[[str], int | None],
) -> list[DailyJob]:
    """Return one daily job per sport in ``DOWNLOAD_RUN_TIMES``.

    A sport runs only while it is listed in ``sports``, read at each run.
    """

    def run_for(sport: str) -> SeasonDownloadRun:
        return SeasonDownloadRun(
            service=service,
            sports=lambda: [sport] if sport in sports() else [],
            latest_season=latest_season,
        )

    return [
        DailyJob(f"season-download-{sport}", at, run_for(sport))
        for sport, at in DOWNLOAD_RUN_TIMES.items()
    ]
