"""Unit tests for automatic job history, recorded runs, and next scheduled times."""

from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from sportsneurd.application.daily_scheduler import DailyJob, SlotJob, next_run_at
from sportsneurd.application.job_history import (
    MAX_RUNS_PER_JOB,
    JobHistory,
    JobOutcome,
    JobRun,
    RecordedRun,
)

CENTRAL = ZoneInfo("America/Chicago")


def _at(hour: int, minute: int = 0) -> datetime:
    return datetime(2027, 1, 1, hour, minute, tzinfo=CENTRAL)


def _run(start: datetime, seconds: float = 5) -> JobRun:
    return JobRun(
        started_at=start,
        finished_at=start + timedelta(seconds=seconds),
        outcome=JobOutcome.COMPLETED,
    )


class Clock:
    def __init__(self, *times: datetime) -> None:
        self._times = list(times)

    def __call__(self) -> datetime:
        return self._times.pop(0)


def test_history_keeps_newest_runs_up_to_the_limit(tmp_path: Path) -> None:
    history = JobHistory(tmp_path / "history.json")
    for day in range(MAX_RUNS_PER_JOB + 2):
        history.record("noon", _run(_at(12) + timedelta(days=day)))

    runs = history.runs("noon")

    assert len(runs) == MAX_RUNS_PER_JOB
    assert runs[0].started_at == _at(12) + timedelta(days=MAX_RUNS_PER_JOB + 1)


def test_history_survives_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "history.json"
    JobHistory(path).record("odds", _run(_at(6), seconds=42))

    runs = JobHistory(path).runs("odds")

    assert runs == [_run(_at(6), seconds=42)]
    assert runs[0].duration_seconds == 42


def test_running_state_is_set_and_cleared_without_being_saved(tmp_path: Path) -> None:
    path = tmp_path / "history.json"
    history = JobHistory(path)

    history.mark_running("odds", _at(6))
    assert history.running_since("odds") == _at(6)
    assert not path.exists()

    history.clear_running("odds")
    assert history.running_since("odds") is None


def test_recorded_run_records_a_completed_run_with_its_duration(tmp_path: Path) -> None:
    history = JobHistory(tmp_path / "history.json")
    clock = Clock(_at(12), _at(12, 3))
    recorded = RecordedRun(
        "predictions-snapshot", lambda now: True, history, clock, retries=True
    )

    assert recorded(_at(12)) is True

    [run] = history.runs("predictions-snapshot")
    assert run.outcome is JobOutcome.COMPLETED
    assert run.duration_seconds == 180


def test_recorded_run_records_and_reraises_a_failure(tmp_path: Path) -> None:
    history = JobHistory(tmp_path / "history.json")

    def broken(now: datetime) -> bool:
        raise RuntimeError("network down")

    recorded = RecordedRun(
        "odds", broken, history, Clock(_at(6), _at(6, 1)), retries=False
    )

    with pytest.raises(RuntimeError, match="network down"):
        recorded(_at(6))

    [run] = history.runs("odds")
    assert run.outcome is JobOutcome.FAILED
    assert run.error == "network down"
    assert history.running_since("odds") is None


def test_retrying_job_that_is_not_done_leaves_no_history(tmp_path: Path) -> None:
    history = JobHistory(tmp_path / "history.json")
    recorded = RecordedRun(
        "season-download-NFL",
        lambda now: False,
        history,
        Clock(_at(6), _at(6, 1)),
        retries=True,
    )

    assert recorded(_at(6)) is False

    assert history.runs("season-download-NFL") == []
    assert history.running_since("season-download-NFL") is None


def test_non_retrying_job_that_is_not_done_is_recorded_as_not_completed(
    tmp_path: Path,
) -> None:
    history = JobHistory(tmp_path / "history.json")
    recorded = RecordedRun(
        "odds", lambda now: False, history, Clock(_at(14), _at(14, 2)), retries=False
    )

    recorded(_at(14))

    [run] = history.runs("odds")
    assert run.outcome is JobOutcome.NOT_COMPLETED


def test_next_run_is_today_before_the_slot_and_tomorrow_after_it() -> None:
    job = DailyJob("predictions-snapshot", time(12, 0), lambda now: True)

    assert next_run_at(job, _at(11, 59)) == _at(12)
    assert next_run_at(job, _at(12, 1)) == _at(12) + timedelta(days=1)


def test_next_run_of_a_slot_job_is_the_next_slot_in_the_day() -> None:
    job = SlotJob("odds", (time(14, 0), time(6, 0)), lambda now: True)

    assert next_run_at(job, _at(7)) == _at(14)
    assert next_run_at(job, _at(15)) == _at(6) + timedelta(days=1)
