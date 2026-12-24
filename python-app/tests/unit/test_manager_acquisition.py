import subprocess
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest

from sportsneurd.application.process_manager import ProcessManager, Worker
from sportsneurd.config import AppSettings


def _worker(port: int) -> Worker:
    process = Mock(spec=subprocess.Popen)
    process.poll.return_value = None
    process.wait.return_value = 0
    log = Mock()
    return Worker(port, process, log, "token")


def test_acquire_reaps_worker_that_exits_after_listener_closes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = ProcessManager(AppSettings(_env_file=None, resource_root=tmp_path))
    exiting = _worker(8288)
    replacement = _worker(8289)
    manager._workers[exiting.port] = exiting
    monkeypatch.setattr(
        manager, "_post", Mock(side_effect=httpx.ConnectError("listener closed"))
    )
    spawn = Mock(return_value=(replacement, "replacement-lease"))
    monkeypatch.setattr(manager, "_spawn", spawn)

    assert manager.acquire() == (8289, "replacement-lease")
    exiting.process.wait.assert_called_once()
    exiting.log.close.assert_called_once()
    exiting.process.terminate.assert_not_called()
    exiting.process.kill.assert_not_called()
    assert manager._workers == {8289: replacement}


def test_acquire_reuses_another_worker_after_reaping_exited_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = ProcessManager(AppSettings(_env_file=None, resource_root=tmp_path))
    exiting, idle = _worker(8288), _worker(8289)
    manager._workers = {exiting.port: exiting, idle.port: idle}
    response = httpx.Response(200, json={"leaseId": "available"})
    monkeypatch.setattr(
        manager,
        "_post",
        Mock(side_effect=[httpx.ConnectError("listener closed"), response]),
    )
    spawn = Mock()
    monkeypatch.setattr(manager, "_spawn", spawn)

    assert manager.acquire() == (idle.port, "available")
    exiting.log.close.assert_called_once()
    assert manager._workers == {idle.port: idle}
    spawn.assert_not_called()


def test_acquire_does_not_discard_or_kill_unreachable_live_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = ProcessManager(AppSettings(_env_file=None, resource_root=tmp_path))
    hung = _worker(8288)
    hung.process.wait.side_effect = subprocess.TimeoutExpired("worker", 1)
    manager._workers[hung.port] = hung
    monkeypatch.setattr(
        manager, "_post", Mock(side_effect=httpx.ConnectError("unreachable"))
    )
    spawn = Mock()
    monkeypatch.setattr(manager, "_spawn", spawn)

    with pytest.raises(RuntimeError, match="worker is not responding"):
        manager.acquire()
    hung.process.wait.assert_called_once()
    assert 0 < hung.process.wait.call_args.kwargs["timeout"] <= 3
    hung.log.close.assert_not_called()
    hung.process.terminate.assert_not_called()
    hung.process.kill.assert_not_called()
    spawn.assert_not_called()
    assert manager._workers == {hung.port: hung}
