"""Own managed worker processes and reserve them through their control API."""

import logging
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from typing import BinaryIO

import httpx

from sportsneurd.application.daily_scheduler import SchedulerLock
from sportsneurd.config import AppSettings
from sportsneurd.ports import bind_first_free_port

logger = logging.getLogger(__name__)

_EXIT_WAIT_SECONDS = 3.0


@dataclass
class Worker:
    port: int
    process: subprocess.Popen[bytes]
    log: BinaryIO
    token: str


class ProcessManager:
    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings
        self.manager_id = secrets.token_urlsafe(16)
        self._workers: dict[int, Worker] = {}
        self._lock = threading.Lock()
        self._closed = False
        self._manager_lock = SchedulerLock(settings.resource_root / ".manager.lock")

    def start(self) -> None:
        if not self._manager_lock.try_acquire():
            raise RuntimeError("manager is already running for this resource root")

    def _url(self, worker: Worker, path: str) -> str:
        host = self.settings.bind_host
        if host in ("0.0.0.0", ""):
            host = "127.0.0.1"
        return f"http://{host}:{worker.port}{path}"

    def _post(
        self, worker: Worker, path: str, *, payload: dict[str, str] | None = None
    ) -> httpx.Response:
        return httpx.post(
            self._url(worker, path),
            headers={"X-Worker-Token": worker.token},
            timeout=3,
            trust_env=False,
            json=payload,
        )

    def _reap(self) -> None:
        for port, worker in list(self._workers.items()):
            if worker.process.poll() is not None:
                worker.log.close()
                del self._workers[port]

    def reap(self) -> None:
        with self._lock:
            self._reap()

    def acquire(self) -> tuple[int, str]:
        with self._lock:
            if self._closed:
                raise RuntimeError("manager is shutting down")
            self._reap()
            for worker in list(self._workers.values()):
                try:
                    response = self._post(worker, "/_worker/acquire")
                    if response.status_code == 200:
                        return worker.port, str(response.json()["leaseId"])
                    if response.status_code != 409:
                        raise RuntimeError("worker reservation failed")
                except httpx.HTTPError as error:
                    try:
                        worker.process.wait(timeout=_EXIT_WAIT_SECONDS)
                    except subprocess.TimeoutExpired:
                        raise RuntimeError("worker is not responding") from error
                    worker.log.close()
                    del self._workers[worker.port]
            worker, lease = self._spawn()
            self._workers[worker.port] = worker
            return worker.port, lease

    def lease_action(self, port: int, lease: str, action: str) -> bool:
        if action not in ("release", "renew"):
            raise ValueError("invalid lease action")
        with self._lock:
            self._reap()
            worker = self._workers.get(port)
            if worker is None:
                return False
            try:
                response = self._post(
                    worker, f"/_worker/{action}", payload={"leaseId": lease}
                )
                if response.status_code == 409:
                    return False
                response.raise_for_status()
                return True
            except httpx.HTTPError as error:
                raise RuntimeError(f"worker {action} failed") from error

    def _spawn(self) -> tuple[Worker, str]:
        if os.name != "posix":
            raise RuntimeError("managed workers require POSIX socket inheritance")
        sock = bind_first_free_port(
            self.settings.bind_host, self.settings.port_start, self.settings.port_end
        )
        log: BinaryIO | None = None
        process: subprocess.Popen[bytes] | None = None
        try:
            log = tempfile.TemporaryFile(mode="w+b", dir=self.settings.resource_root)
            token = secrets.token_urlsafe(32)
            env = os.environ.copy()
            env.update(
                {
                    "SPORTSNEURD_PROCESS_MANAGER": "false",
                    "SPORTSNEURD_WORKER_TOKEN": token,
                    "SPORTSNEURD_MANAGER_ID": self.manager_id,
                    "SPORTSNEURD_WORKER_SOCKET_FD": str(sock.fileno()),
                    "SPORTSNEURD_WORKER_LOG_FD": str(log.fileno()),
                    "SPORTSNEURD_RESOURCE_ROOT": str(self.settings.resource_root),
                    "SPORTSNEURD_WORKER_IDLE_MINUTES": str(
                        self.settings.worker_idle_minutes
                    ),
                    "SPORTSNEURD_WORKER_LEASE_SECONDS": str(
                        self.settings.worker_lease_seconds
                    ),
                    "PYTHONUNBUFFERED": "1",
                }
            )
            process = subprocess.Popen(
                [sys.executable, "-m", "sportsneurd.main"],
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
                pass_fds=(sock.fileno(), log.fileno()),
            )
            worker = Worker(int(sock.getsockname()[1]), process, log, token)
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(
                        f"worker exited during startup (exit code {process.returncode})"
                    )
                try:
                    response = self._post(worker, "/_worker/ready")
                    if response.status_code == 200:
                        return worker, str(response.json()["leaseId"])
                except httpx.HTTPError:
                    pass
                time.sleep(0.1)
            raise RuntimeError("worker startup timed out")
        except BaseException:
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            if log is not None:
                log.close()
            raise
        finally:
            sock.close()

    def close(self) -> None:
        try:
            with self._lock:
                self._closed = True
                self._reap()
                for worker in self._workers.values():
                    try:
                        self._post(worker, "/_worker/drain").raise_for_status()
                    except httpx.HTTPError:
                        logger.exception(
                            "could not drain worker on port %d", worker.port
                        )
                    finally:
                        worker.log.close()
                self._workers.clear()
        finally:
            self._manager_lock.release()
