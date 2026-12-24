"""In-memory activity status for the running process.

Run threads write to the service. Request threads read snapshots from it.
Every run this process starts is kept until the process exits.
Nothing is written to disk.
"""

import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum

from sportsneurd.domain.errors import ConflictError, NotFoundError


class RunType(Enum):
    SINGLE_TRAINING = "SINGLE_TRAINING"
    BATCH_TRAINING = "BATCH_TRAINING"
    SIMULATION = "SIMULATION"
    DOWNLOAD = "DOWNLOAD"
    ODDS_DOWNLOAD = "ODDS_DOWNLOAD"


class Outcome(Enum):
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


@dataclass(frozen=True)
class Progress:
    current: int
    total: int

    @property
    def percent(self) -> float:
        return round(self.current * 100 / self.total, 2) if self.total else 0.0


@dataclass(frozen=True)
class RunSnapshot:
    run_type: RunType
    sport: str
    correlation_id: str
    started_at_millis: int
    ended_at_millis: int | None
    activity: str | None
    progress: Progress | None
    outcome: Outcome | None
    saved_networks: int | None = None
    request_body: Mapping[str, object] | None = None
    data_locations: tuple[str, ...] = ()
    result: str | None = None
    estimated_remaining_seconds: float | None = None

    @property
    def state(self) -> str:
        return "RUNNING" if self.ended_at_millis is None else "IDLE"

    def to_dict(self) -> dict[str, object]:
        progress = None
        if self.progress is not None:
            progress = {
                "current": self.progress.current,
                "total": self.progress.total,
                "percent": self.progress.percent,
            }
        return {
            "state": self.state,
            "runType": self.run_type.value,
            "sport": self.sport,
            "correlationId": self.correlation_id,
            "startedAtMillis": self.started_at_millis,
            "endedAtMillis": self.ended_at_millis,
            "activity": self.activity,
            "progress": progress,
            "outcome": self.outcome.value if self.outcome else None,
            "savedNetworks": self.saved_networks,
            "requestBody": (
                dict(self.request_body) if self.request_body is not None else None
            ),
            "dataLocations": list(self.data_locations),
            "result": self.result,
            "estimatedRemainingSeconds": self.estimated_remaining_seconds,
        }


@dataclass(frozen=True)
class StatusSnapshot:
    port: int | None
    runs: tuple[RunSnapshot, ...]
    started_at_millis: int

    def to_dict(self) -> dict[str, object]:
        return {
            "port": self.port,
            "startedAtMillis": self.started_at_millis,
            "runs": [run.to_dict() for run in self.runs],
        }


def _now_millis() -> int:
    return int(time.time() * 1000)


@dataclass
class _RunRecord:
    run_type: RunType
    sport: str
    correlation_id: str
    started_at_millis: int
    ended_at_millis: int | None = None
    activity: str | None = None
    progress: Progress | None = None
    outcome: Outcome | None = None
    saved_networks: int | None = None
    request_body: Mapping[str, object] | None = None
    data_locations: tuple[str, ...] = ()
    result: str | None = None
    estimated_remaining_seconds: float | None = None

    def freeze(self) -> RunSnapshot:
        return RunSnapshot(
            run_type=self.run_type,
            sport=self.sport,
            correlation_id=self.correlation_id,
            started_at_millis=self.started_at_millis,
            ended_at_millis=self.ended_at_millis,
            activity=self.activity,
            progress=self.progress,
            outcome=self.outcome,
            saved_networks=self.saved_networks,
            request_body=self.request_body,
            data_locations=self.data_locations,
            result=self.result,
            estimated_remaining_seconds=self.estimated_remaining_seconds,
        )


class StatusService:
    """Holds every run this process has started, in memory, until exit."""

    def __init__(self, port: int | None = None) -> None:
        self._lock = threading.Lock()
        self._port = port
        self._started_at_millis = _now_millis()
        self._runs: dict[str, _RunRecord] = {}
        self._last_run_end = time.monotonic()

    def bind_port(self, port: int) -> None:
        with self._lock:
            self._port = port

    def start_run(
        self,
        run_type: RunType,
        sport: str,
        correlation_id: str,
        request_body: Mapping[str, object] | None = None,
        data_locations: Sequence[str] = (),
    ) -> None:
        with self._lock:
            is_batch = run_type is RunType.BATCH_TRAINING
            self._runs[correlation_id] = _RunRecord(
                run_type=run_type,
                sport=sport,
                correlation_id=correlation_id,
                started_at_millis=_now_millis(),
                saved_networks=0 if is_batch else None,
                request_body=dict(request_body) if request_body is not None else None,
                data_locations=tuple(data_locations),
            )

    def record_saved_network(self, correlation_id: str) -> None:
        with self._lock:
            run = self._runs[correlation_id]
            assert run.saved_networks is not None
            run.saved_networks += 1

    def set_result(self, correlation_id: str, result: str) -> None:
        with self._lock:
            self._runs[correlation_id].result = result

    def dismiss_run(self, correlation_id: str) -> None:
        """Remove a finished run and its result from memory."""
        with self._lock:
            run = self._runs.get(correlation_id)
            if run is None:
                raise NotFoundError(f"no run with correlation id {correlation_id}")
            if run.ended_at_millis is None:
                raise ConflictError("cannot dismiss a run that is still active")
            del self._runs[correlation_id]

    def set_activity(
        self,
        correlation_id: str,
        activity: str,
        progress: Progress | None = None,
        estimated_remaining_seconds: float | None = None,
    ) -> None:
        with self._lock:
            run = self._runs[correlation_id]
            run.activity = activity
            run.progress = progress
            run.estimated_remaining_seconds = estimated_remaining_seconds

    def end_run(self, correlation_id: str, outcome: Outcome) -> None:
        with self._lock:
            run = self._runs[correlation_id]
            run.ended_at_millis = _now_millis()
            run.outcome = outcome
            run.progress = None
            self._last_run_end = time.monotonic()

    def snapshot(self) -> StatusSnapshot:
        with self._lock:
            return StatusSnapshot(
                port=self._port,
                runs=tuple(record.freeze() for record in self._runs.values()),
                started_at_millis=self._started_at_millis,
            )

    def has_active_runs(self) -> bool:
        with self._lock:
            return any(run.ended_at_millis is None for run in self._runs.values())

    def activity(self) -> tuple[bool, float]:
        with self._lock:
            return (
                any(run.ended_at_millis is None for run in self._runs.values()),
                self._last_run_end,
            )


_process_status_lock = threading.Lock()
_process_status: StatusService | None = None


def process_status() -> StatusService:
    """Return the status service shared by every component in this process."""
    global _process_status
    with _process_status_lock:
        if _process_status is None:
            _process_status = StatusService()
        return _process_status
