import io
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest

from sportsneurd.application.process_manager import ProcessManager, Worker
from sportsneurd.config import AppSettings
from sportsneurd.ports import NoFreePortError


def test_acquire_waits_for_real_exiting_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = ProcessManager(AppSettings(_env_file=None, resource_root=tmp_path))
    process = subprocess.Popen(
        [sys.executable, "-c", "import sys; sys.stdin.buffer.read(1)"],
        stdin=subprocess.PIPE,
    )
    assert process.stdin is not None
    log = io.BytesIO()
    exiting = Worker(8288, process, log, "token")
    replacement = Worker(8289, Mock(spec=subprocess.Popen), io.BytesIO(), "token")
    manager._workers[exiting.port] = exiting
    allow_exit = threading.Event()

    def exit_after_disconnect() -> None:
        allow_exit.wait(timeout=5)
        if process.poll() is None:
            process.stdin.write(b"x")
            process.stdin.flush()

    thread = threading.Thread(target=exit_after_disconnect)
    thread.start()

    def disconnected(worker: Worker, path: str) -> httpx.Response:
        assert worker is exiting
        assert process.poll() is None
        allow_exit.set()
        raise httpx.ConnectError("listener closed")

    monkeypatch.setattr(manager, "_post", disconnected)
    monkeypatch.setattr(manager, "_spawn", lambda: (replacement, "lease"))
    try:
        assert manager.acquire() == (replacement.port, "lease")
        assert process.poll() == 0
        assert log.closed
    finally:
        allow_exit.set()
        thread.join(timeout=5)
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=5)
        process.stdin.close()


def test_real_worker_start_reuse_logs_and_idle_exit(tmp_path: Path) -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    settings = AppSettings(
        _env_file=None,
        resource_root=tmp_path,
        port_start=port,
        port_end=port,
        worker_idle_minutes=0.018,
        worker_lease_seconds=10,
    )
    manager = ProcessManager(settings)
    worker = None
    try:
        actual_port, lease = manager.acquire()
        worker = manager._workers[actual_port]
        assert actual_port == port
        url = f"http://127.0.0.1:{port}"
        with httpx.Client(trust_env=False, timeout=5) as client:
            status = client.get(f"{url}/status").json()
            assert status["role"] == "worker"
            assert status["managerId"] == manager.manager_id
            assert status["pid"] == worker.process.pid
            assert client.post(f"{url}/nfl/networks", json={}).status_code == 409
            assert client.post(
                f"{url}/nfl/networks", json={}, headers={"X-Worker-Lease": lease}
            ).status_code == 400
            logs = client.get(f"{url}/status/logs", params={"offset": 0}).json()
            assert "sportsneurd listening" in logs["text"]
            assert logs["offset"] > 0
            time.sleep(1.5)
            assert worker.process.poll() is None
            assert manager.lease_action(port, lease, "renew")
            assert manager.lease_action(port, lease, "release")
            same_port, new_lease = manager.acquire()
            assert same_port == port
            assert new_lease != lease
            assert not manager.lease_action(port, lease, "release")
            assert manager.lease_action(port, new_lease, "release")
            deadline = time.monotonic() + 10
            samples = 0
            while time.monotonic() < deadline and worker.process.poll() is None:
                try:
                    metrics = client.get(f"{url}/status/metrics")
                    metrics.raise_for_status()
                    for field in ("diskReadBytes", "diskWriteBytes"):
                        value = metrics.json()[field]
                        assert value is None or isinstance(value, int)
                        if sys.platform in ("darwin", "linux", "win32"):
                            assert isinstance(value, int)
                    samples += 1
                except httpx.ConnectError:
                    break
                time.sleep(0.1)
            assert samples > 0
            worker.process.wait(timeout=10)
            manager.reap()
            assert worker.log.closed
    finally:
        manager.close()
        if worker is not None and worker.process.poll() is None:
            worker.process.terminate()
            worker.process.wait(timeout=10)


def test_acquire_reports_port_exhaustion(tmp_path: Path) -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        port = sock.getsockname()[1]
        manager = ProcessManager(
            AppSettings(
                _env_file=None,
                resource_root=tmp_path,
                port_start=port,
                port_end=port,
            )
        )
        try:
            with pytest.raises(NoFreePortError):
                manager.acquire()
        finally:
            manager.close()


def test_real_worker_manual_shutdown_when_idle(tmp_path: Path) -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    manager = ProcessManager(
        AppSettings(
            _env_file=None,
            resource_root=tmp_path,
            port_start=port,
            port_end=port,
        )
    )
    worker = None
    try:
        port, lease = manager.acquire()
        worker = manager._workers[port]
        with httpx.Client(trust_env=False, timeout=5) as client:
            url = f"http://127.0.0.1:{port}/status/shutdown"
            assert client.post(url).status_code == 409
            assert worker.process.poll() is None
            assert manager.lease_action(port, lease, "release")
            assert client.post(url).status_code == 202
        worker.process.wait(timeout=10)
        manager.reap()
        assert worker.log.closed
    finally:
        manager.close()
        if worker is not None and worker.process.poll() is None:
            worker.process.terminate()
            worker.process.wait(timeout=10)
