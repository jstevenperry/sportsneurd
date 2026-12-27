"""The scheduled daily odds download, for each configured sport."""

import logging
from collections.abc import Callable, Sequence
from datetime import datetime, time
from typing import Protocol

from sportsneurd.application.odds_download import OddsDownloadResult
from sportsneurd.status import Outcome

logger = logging.getLogger(__name__)

ODDS_RUN_TIMES = (time(6, 0), time(14, 0))


def odds_run_times() -> tuple[time, ...]:
    """The daily odds run times in America/Chicago."""
    return ODDS_RUN_TIMES


class OddsDownloader(Protocol):
    def download(self, sport: str) -> OddsDownloadResult: ...


class OddsDownloadRun:
    """Downloads odds for every sport. Returns False if any sport failed, so the job
    retries."""

    def __init__(
        self,
        downloader: OddsDownloader,
        sports: Sequence[str] | Callable[[], Sequence[str]],
    ) -> None:
        self._downloader = downloader
        self._sports = sports if callable(sports) else (lambda: tuple(sports))

    def __call__(self, now: datetime) -> bool:
        all_completed = True
        for sport in self._sports():
            try:
                result = self._downloader.download(sport)
            except Exception as error:
                logger.error(
                    "scheduled odds download failed sport=%s error=%s", sport, error
                )
                all_completed = False
                continue
            if result.outcome is not Outcome.COMPLETED:
                logger.warning(
                    "scheduled odds download sport=%s: %s", sport, result.message
                )
                all_completed = False
        return all_completed
