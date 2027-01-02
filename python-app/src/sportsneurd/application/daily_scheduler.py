"""Runs daily jobs at fixed Central times, in at most one SportsNeurd process."""

import asyncio
import fcntl
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import IO

from sportsneurd.application.odds_download import CENTRAL_TIME

logger = logging.getLogger(__name__)

RETRY_INTERVAL = timedelta(minutes=15)
LOCK_RETRY_INTERVAL_SECONDS = 60
LOCK_FILE_NAME = ".daily_scheduler.lock"


def _slot(day: date, at: time) -> datetime:
    return datetime.combine(day, at, tzinfo=CENTRAL_TIME)


def _seconds_until(now: datetime, wake: datetime) -> float:
    return wake.timestamp() - now.timestamp()


class SchedulerLock:
    """An exclusive OS file lock, released automatically when the process exits."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._file: IO[str] | None = None

    def try_acquire(self) -> bool:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        handle = self._path.open("a")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.close()
            return False
        self._file = handle
        return True

    def release(self) -> None:
        if self._file is None:
            return
        fcntl.flock(self._file.fileno(), fcntl.LOCK_UN)
        self._file.close()
        self._file = None


@dataclass
class DailyJob:
    """A job that runs once a day at ``at``.

    ``run`` returns True when the job is done for the day. It returns False to
    retry in 15 minutes. An exception counts as done, so a failing job never
    repeats within the same day. A process that starts after ``at`` skips that
    day's run, so restarts never trigger a job that already missed its slot.
    """

    name: str
    at: time
    run: Callable[[datetime], bool]

    def __post_init__(self) -> None:
        self._completed_for: date | None = None
        self._checked_after_start = False

    def advance(self, now: datetime) -> datetime:
        """Run the job if it is due, and return the next time it needs attention."""
        slot = _slot(now.date(), self.at)
        if now < slot:
            return slot
        today = now.date()
        if not self._checked_after_start:
            self._checked_after_start = True
            if now > slot:
                self._completed_for = today
        if self._completed_for != today and self._run_once(now):
            self._completed_for = today
        next_slot = _slot(today + timedelta(days=1), self.at)
        if self._completed_for == today:
            return next_slot
        return min(now + RETRY_INTERVAL, next_slot)

    def _run_once(self, now: datetime) -> bool:
        try:
            return self.run(now)
        except Exception as error:
            logger.error("scheduled job %s failed: %s", self.name, error)
            return True


@dataclass
class SlotJob:
    """A job that runs once at each time in ``slots``, every day.

    A slot that is missed while the process is down is skipped, and a failed run is
    not retried; the next slot is the next attempt. A process that starts after a
    slot skips that slot.
    """

    name: str
    slots: tuple[time, ...]
    run: Callable[[datetime], bool]

    def __post_init__(self) -> None:
        self._done: set[datetime] = set()
        self._checked_after_start = False

    @property
    def at(self) -> time:
        return self.slots[0]

    def advance(self, now: datetime) -> datetime:
        """Run each due slot once, and return the next time it needs attention."""
        today = now.date()
        slots = [_slot(today, at) for at in self.slots]
        self._done = {slot for slot in self._done if slot.date() == today}
        if not self._checked_after_start:
            self._checked_after_start = True
            self._done.update(slot for slot in slots if slot < now)
        for slot in slots:
            if slot <= now and slot not in self._done:
                self._done.add(slot)
                self._run_once(now)
        upcoming = [slot for slot in slots if slot > now and slot not in self._done]
        if upcoming:
            return min(upcoming)
        return _slot(today + timedelta(days=1), self.slots[0])

    def _run_once(self, now: datetime) -> None:
        try:
            self.run(now)
        except Exception as error:
            logger.error("scheduled job %s failed: %s", self.name, error)


class DailyScheduler:
    def __init__(
        self,
        *,
        jobs: Sequence[DailyJob | SlotJob],
        lock: SchedulerLock,
        clock: Callable[[], datetime] = lambda: datetime.now(CENTRAL_TIME),
    ) -> None:
        self._jobs = sorted(jobs, key=lambda job: job.at)
        self._lock = lock
        self._clock = clock

    @property
    def jobs(self) -> tuple[DailyJob | SlotJob, ...]:
        return tuple(self._jobs)

    def step(self, now: datetime) -> datetime:
        """Run every due job, in time order, and return the next wake time."""
        now = now.astimezone(CENTRAL_TIME)
        return min(job.advance(now) for job in self._jobs)

    async def run(self) -> None:
        while not self._lock.try_acquire():
            await asyncio.sleep(LOCK_RETRY_INTERVAL_SECONDS)
        logger.info(
            "daily scheduler running jobs: %s",
            ", ".join(job.name for job in self._jobs),
        )
        try:
            while True:
                wake = await asyncio.to_thread(self.step, self._clock())
                delay = _seconds_until(self._clock(), wake)
                await asyncio.sleep(max(delay, 0.0))
        finally:
            self._lock.release()


def job_times(job: DailyJob | SlotJob) -> tuple[time, ...]:
    """The Central times at which ``job`` is scheduled each day."""
    return tuple(sorted(job.slots)) if isinstance(job, SlotJob) else (job.at,)


def next_run_at(job: DailyJob | SlotJob, now: datetime) -> datetime:
    """The next scheduled time of ``job`` after ``now``, whether or not it ran."""
    now = now.astimezone(CENTRAL_TIME)
    for day_offset in (0, 1):
        day = now.date() + timedelta(days=day_offset)
        for at in job_times(job):
            slot = _slot(day, at)
            if slot > now:
                return slot
    raise AssertionError("a job with no scheduled times has no next run")
