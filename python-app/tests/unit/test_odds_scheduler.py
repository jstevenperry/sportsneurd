"""Unit tests for the scheduled odds download run."""

from datetime import datetime, time
from zoneinfo import ZoneInfo

from sportsneurd.application.odds_download import OddsDownloadResult
from sportsneurd.application.odds_scheduler import OddsDownloadRun, odds_run_times
from sportsneurd.status import Outcome

CENTRAL = ZoneInfo("America/Chicago")


def at(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=CENTRAL)


class FakeOddsDownloader:
    def __init__(self, failing: set[str] | None = None) -> None:
        self.calls: list[str] = []
        self.failing = set(failing or ())

    def download(self, sport: str) -> OddsDownloadResult:
        self.calls.append(sport)
        outcome = Outcome.FAILED if sport in self.failing else Outcome.COMPLETED
        return OddsDownloadResult("job", sport, outcome, "message")


def test_odds_run_downloads_every_sport_and_reports_done() -> None:
    downloader = FakeOddsDownloader()

    done = OddsDownloadRun(downloader, ["NBA", "NFL"])(at(2026, 12, 21, 6, 0))

    assert done is True
    assert downloader.calls == ["NBA", "NFL"]


def test_odds_run_reports_not_done_when_a_sport_fails() -> None:
    downloader = FakeOddsDownloader(failing={"NFL"})
    run = OddsDownloadRun(downloader, ["NBA", "NFL"])

    assert run(at(2026, 12, 21, 6, 0)) is False

    downloader.failing.clear()
    assert run(at(2026, 12, 21, 6, 15)) is True
    assert downloader.calls == ["NBA", "NFL", "NBA", "NFL"]


def test_odds_runs_at_six_and_fourteen_central() -> None:
    assert odds_run_times() == (time(6, 0), time(14, 0))
