"""Read-only admin endpoint that lists the automatic jobs and their recent runs."""

from collections.abc import Callable, Sequence
from datetime import datetime

from fastapi import APIRouter

from sportsneurd.application.daily_scheduler import (
    DailyJob,
    SlotJob,
    job_times,
    next_run_at,
)
from sportsneurd.application.job_history import JobHistory, JobRun
from sportsneurd.application.odds_download import CENTRAL_TIME


def _run_json(run: JobRun) -> dict[str, object]:
    return {
        "startedAt": run.started_at.isoformat(),
        "finishedAt": run.finished_at.isoformat(),
        "durationSeconds": run.duration_seconds,
        "outcome": run.outcome.value,
        "error": run.error,
    }


def create_jobs_router(
    jobs: Sequence[DailyJob | SlotJob],
    history: JobHistory,
    clock: Callable[[], datetime] = lambda: datetime.now(CENTRAL_TIME),
) -> APIRouter:
    router = APIRouter(prefix="/admin", tags=["admin"])

    @router.get("/jobs")
    def list_jobs() -> dict[str, object]:
        now = clock()
        return {
            "jobs": [
                {
                    "name": job.name,
                    "times": [at.strftime("%H:%M") for at in job_times(job)],
                    "nextRunAt": next_run_at(job, now).isoformat(),
                    "runningSince": (
                        started.isoformat()
                        if (started := history.running_since(job.name)) is not None
                        else None
                    ),
                    "runs": [_run_json(run) for run in history.runs(job.name)],
                }
                for job in jobs
            ]
        }

    return router
