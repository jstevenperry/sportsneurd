"""Unit tests for the scheduled prediction snapshot run."""

import threading
import time as time_module
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from sportsneurd.application.snapshot_scheduler import (
    SNAPSHOT_RUN_TIME,
    SnapshotRun,
    SnapshotService,
    snapshot_job,
)

CENTRAL = ZoneInfo("America/Chicago")
UI_APP = Path("/repo/ui-app")


class FakeRunner:
    def __init__(self, returncode: int) -> None:
        self.returncode = returncode
        self.calls: list[tuple[list[str], Path]] = []

    def __call__(self, command: list[str], cwd: Path) -> int:
        self.calls.append((command, cwd))
        return self.returncode


def test_runs_snapshot_command_in_ui_app_and_is_done_on_success() -> None:
    runner = FakeRunner(returncode=0)
    run = SnapshotRun(ui_app_dir=UI_APP, runner=runner)

    done = run(datetime(2027, 1, 1, 12, 0, tzinfo=CENTRAL))

    assert done is True
    assert runner.calls == [(["npm", "run", "snapshot:predictions"], UI_APP)]


def test_failed_snapshot_counts_as_done_for_the_day() -> None:
    runner = FakeRunner(returncode=1)
    run = SnapshotRun(ui_app_dir=UI_APP, runner=runner)

    assert run(datetime(2027, 1, 1, 12, 0, tzinfo=CENTRAL)) is True
    assert len(runner.calls) == 1


def test_snapshot_job_runs_at_noon_central() -> None:
    job = snapshot_job(ui_app_dir=UI_APP, runner=FakeRunner(returncode=0))

    assert job.name == "predictions-snapshot"
    assert job.at == time(12, 0) == SNAPSHOT_RUN_TIME


def test_service_runs_one_snapshot_at_a_time() -> None:
    release = threading.Event()
    started = threading.Event()
    calls: list[tuple[list[str], Path]] = []

    def blocking_runner(command: list[str], cwd: Path) -> int:
        calls.append((command, cwd))
        started.set()
        release.wait(timeout=5)
        return 0

    service = SnapshotService(ui_app_dir=UI_APP, runner=blocking_runner)

    assert service.start("nfl") is True
    assert started.wait(timeout=5)
    assert service.start("nba") is False

    release.set()
    deadline = time_module.monotonic() + 5
    while service.is_running and time_module.monotonic() < deadline:
        time_module.sleep(0.01)

    assert service.start("nba") is True
    assert calls[0] == (["npm", "run", "snapshot:predictions", "--", "nfl"], UI_APP)
