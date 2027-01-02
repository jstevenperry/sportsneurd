"""Records the recent runs of automatic jobs, kept in a JSON file across restarts."""

import json
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from sportsneurd.application.daily_scheduler import DailyJob, SlotJob

MAX_RUNS_PER_JOB = 10
JOB_HISTORY_FILE_NAME = "job_history.json"


class JobOutcome(StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"
    NOT_COMPLETED = "not_completed"


@dataclass(frozen=True)
class JobRun:
    started_at: datetime
    finished_at: datetime
    outcome: JobOutcome
    error: str | None = None

    @property
    def duration_seconds(self) -> float:
        return (self.finished_at - self.started_at).total_seconds()


def _to_json(run: JobRun) -> dict[str, Any]:
    return {
        "startedAt": run.started_at.isoformat(),
        "finishedAt": run.finished_at.isoformat(),
        "outcome": run.outcome.value,
        "error": run.error,
    }


def _from_json(data: dict[str, Any]) -> JobRun:
    return JobRun(
        started_at=datetime.fromisoformat(data["startedAt"]),
        finished_at=datetime.fromisoformat(data["finishedAt"]),
        outcome=JobOutcome(data["outcome"]),
        error=data["error"],
    )


class JobHistory:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._runs: dict[str, list[JobRun]] = self._load()
        self._running: dict[str, datetime] = {}

    def _load(self) -> dict[str, list[JobRun]]:
        if not self._path.exists():
            return {}
        raw = json.loads(self._path.read_text(encoding="utf-8"))
        return {name: [_from_json(run) for run in runs] for name, runs in raw.items()}

    def _save(self) -> None:
        raw = {
            name: [_to_json(run) for run in runs] for name, runs in self._runs.items()
        }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temp = self._path.with_suffix(".tmp")
        temp.write_text(json.dumps(raw, indent=2), encoding="utf-8")
        os.replace(temp, self._path)

    def mark_running(self, name: str, started_at: datetime) -> None:
        with self._lock:
            self._running[name] = started_at

    def clear_running(self, name: str) -> None:
        with self._lock:
            self._running.pop(name, None)

    def running_since(self, name: str) -> datetime | None:
        with self._lock:
            return self._running.get(name)

    def record(self, name: str, run: JobRun) -> None:
        with self._lock:
            self._runs[name] = [run, *self._runs.get(name, [])][:MAX_RUNS_PER_JOB]
            self._save()

    def runs(self, name: str) -> list[JobRun]:
        with self._lock:
            return list(self._runs.get(name, []))


class RecordedRun:
    """Wraps a job's run so each finished run is recorded with its duration.

    A retrying job that is not done yet is not recorded, so a job that retries every
    15 minutes does not fill its history. Its run still clears the running state.
    """

    def __init__(
        self,
        name: str,
        run: Callable[[datetime], bool],
        history: JobHistory,
        clock: Callable[[], datetime],
        *,
        retries: bool,
    ) -> None:
        self._name = name
        self._run = run
        self._history = history
        self._clock = clock
        self._retries = retries

    def __call__(self, now: datetime) -> bool:
        started = self._clock()
        self._history.mark_running(self._name, started)
        try:
            result = self._run(now)
        except Exception as error:
            self._finish(started, JobOutcome.FAILED, str(error))
            raise
        if result is False and self._retries:
            self._history.clear_running(self._name)
            return result
        outcome = JobOutcome.NOT_COMPLETED if result is False else JobOutcome.COMPLETED
        self._finish(started, outcome, None)
        return result

    def _finish(
        self, started: datetime, outcome: JobOutcome, error: str | None
    ) -> None:
        finished = self._clock()
        self._history.clear_running(self._name)
        self._history.record(self._name, JobRun(started, finished, outcome, error))


def record_job(
    job: DailyJob | SlotJob,
    history: JobHistory,
    clock: Callable[[], datetime],
) -> DailyJob | SlotJob:
    """Return a copy of ``job`` whose runs are recorded in ``history``."""
    retries = isinstance(job, DailyJob)
    run = RecordedRun(job.name, job.run, history, clock, retries=retries)
    if isinstance(job, SlotJob):
        return SlotJob(job.name, job.slots, run)
    return DailyJob(job.name, job.at, run)
