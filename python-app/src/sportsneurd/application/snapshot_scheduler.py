"""The scheduled noon prediction snapshot, run by the backend like the download jobs."""

import logging
import subprocess
import threading
from collections.abc import Callable
from datetime import datetime, time
from pathlib import Path

from sportsneurd.application.daily_scheduler import DailyJob

logger = logging.getLogger(__name__)

SNAPSHOT_RUN_TIME = time(12, 0)
SNAPSHOT_COMMAND = ["npm", "run", "snapshot:predictions"]

Runner = Callable[[list[str], Path], int]


def run_command(command: list[str], cwd: Path) -> int:
    return subprocess.run(command, cwd=cwd, check=False).returncode


class SnapshotRun:
    """Runs the UI snapshot script. A failed run counts as done for the day, like the
    download jobs, so it is not repeated. The failure is logged."""

    def __init__(self, *, ui_app_dir: Path, runner: Runner = run_command) -> None:
        self._ui_app_dir = ui_app_dir
        self._runner = runner

    def __call__(self, now: datetime) -> bool:
        returncode = self._runner(SNAPSHOT_COMMAND, self._ui_app_dir)
        if returncode != 0:
            logger.error(
                "scheduled prediction snapshot failed returncode=%s", returncode
            )
        else:
            logger.info("scheduled prediction snapshot finished")
        return True


def snapshot_job(*, ui_app_dir: Path, runner: Runner = run_command) -> DailyJob:
    return DailyJob(
        "predictions-snapshot",
        SNAPSHOT_RUN_TIME,
        SnapshotRun(ui_app_dir=ui_app_dir, runner=runner),
    )


class SnapshotService:
    """Starts an ad-hoc snapshot in a background thread. Only one run at a time."""

    def __init__(self, *, ui_app_dir: Path, runner: Runner = run_command) -> None:
        self._ui_app_dir = ui_app_dir
        self._runner = runner
        self._lock = threading.Lock()
        self._running = False

    @property
    def is_running(self) -> bool:
        return self._running

    def start(self, sport: str) -> bool:
        with self._lock:
            if self._running:
                return False
            self._running = True
        threading.Thread(target=self._run, args=(sport,), daemon=True).start()
        return True

    def _run(self, sport: str) -> None:
        command = [*SNAPSHOT_COMMAND, "--", sport.lower()]
        try:
            returncode = self._runner(command, self._ui_app_dir)
            if returncode != 0:
                logger.error(
                    "ad-hoc prediction snapshot failed returncode=%s", returncode
                )
            else:
                logger.info("ad-hoc prediction snapshot finished")
        except Exception:
            logger.exception("ad-hoc prediction snapshot crashed")
        finally:
            with self._lock:
                self._running = False
