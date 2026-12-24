import os
import threading

import pytest

from sportsneurd.application.worker_lifecycle import (
    InvalidWorkerLease,
    WorkerLifecycle,
    read_log,
)
from sportsneurd.status import Outcome, RunType, StatusService


def test_lease_is_exclusive_and_blocks_idle_shutdown() -> None:
    status = StatusService()
    lifecycle = WorkerLifecycle(status, idle_seconds=1)
    lease = lifecycle.acquire()
    assert lease
    assert lifecycle.acquire() is None
    assert not lifecycle.should_stop(now=lifecycle.last_activity + 100)
    assert not lifecycle.release("wrong")
    assert lifecycle.release(lease)
    assert lifecycle.should_stop(now=lifecycle.last_activity + 2)
    assert not lifecycle.begin_request()


def test_active_requests_and_runs_block_reservation_and_shutdown() -> None:
    status = StatusService()
    lifecycle = WorkerLifecycle(status, idle_seconds=1)
    assert lifecycle.begin_request()
    assert lifecycle.acquire() is None
    assert not lifecycle.should_stop(now=lifecycle.last_activity + 100)
    status.start_run(RunType.SIMULATION, "nfl", "one")
    lifecycle.end_request()
    assert lifecycle.acquire() is None
    assert not lifecycle.should_stop(now=lifecycle.last_activity + 100)
    status.end_run("one", Outcome.COMPLETED)
    assert lifecycle.acquire()


def test_concurrent_acquisition_has_one_winner() -> None:
    lifecycle = WorkerLifecycle(StatusService(), idle_seconds=1)
    barrier = threading.Barrier(8)
    results = []

    def acquire() -> None:
        barrier.wait()
        results.append(lifecycle.acquire())

    threads = [threading.Thread(target=acquire) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sum(result is not None for result in results) == 1


def test_lease_check_and_request_start_are_atomic(monkeypatch) -> None:
    now = [100.0]
    monkeypatch.setattr("time.monotonic", lambda: now[0])
    lifecycle = WorkerLifecycle(StatusService(), idle_seconds=100, lease_seconds=10)
    lease = lifecycle.acquire()
    with pytest.raises(InvalidWorkerLease):
        lifecycle.begin_request(require_lease=True)
    with pytest.raises(InvalidWorkerLease):
        lifecycle.begin_request(require_lease=True, lease="wrong")
    now[0] += 11
    with pytest.raises(InvalidWorkerLease):
        lifecycle.begin_request(require_lease=True, lease=lease)
    new_lease = lifecycle.acquire()
    assert new_lease != lease
    assert lifecycle.begin_request(require_lease=True, lease=new_lease)
    assert lifecycle.release(new_lease)
    assert lifecycle.acquire() is None
    lifecycle.end_request()
    assert lifecycle.acquire()


def test_read_after_expiry_cannot_revive_old_lease(monkeypatch) -> None:
    now = [100.0]
    monkeypatch.setattr("time.monotonic", lambda: now[0])
    lifecycle = WorkerLifecycle(StatusService(), idle_seconds=100, lease_seconds=10)
    lease = lifecycle.acquire()
    now[0] += 11
    assert lifecycle.begin_request()
    lifecycle.end_request()
    with pytest.raises(InvalidWorkerLease):
        lifecycle.begin_request(require_lease=True, lease=lease)


def test_protected_long_request_prevents_lease_expiry(monkeypatch) -> None:
    now = [100.0]
    monkeypatch.setattr("time.monotonic", lambda: now[0])
    lifecycle = WorkerLifecycle(StatusService(), idle_seconds=100, lease_seconds=10)
    lease = lifecycle.acquire()
    assert lifecycle.begin_request(require_lease=True, lease=lease)
    now[0] += 100
    assert lifecycle.renew(lease)
    lifecycle.end_request()
    assert lifecycle.begin_request(require_lease=True, lease=lease)
    lifecycle.end_request()


def test_abandoned_lease_expires_but_in_flight_work_keeps_it(monkeypatch) -> None:
    now = [100.0]
    monkeypatch.setattr(
        "sportsneurd.application.worker_lifecycle.time.monotonic", lambda: now[0]
    )
    lifecycle = WorkerLifecycle(StatusService(), idle_seconds=100, lease_seconds=10)
    lease = lifecycle.acquire()
    now[0] += 9
    assert lifecycle.begin_request()
    now[0] += 20
    assert lifecycle.acquire() is None
    lifecycle.end_request()
    now[0] += 9
    assert lifecycle.renew(lease)
    now[0] += 11
    assert not lifecycle.renew(lease)
    assert lifecycle.acquire()


def test_lease_survives_async_run(monkeypatch) -> None:
    now = [100.0]
    monkeypatch.setattr("time.monotonic", lambda: now[0])
    status = StatusService()
    lifecycle = WorkerLifecycle(status, idle_seconds=100, lease_seconds=10)
    lease = lifecycle.acquire()
    status.start_run(RunType.SIMULATION, "nfl", "one")
    now[0] += 30
    assert lifecycle.acquire() is None
    status.end_run("one", Outcome.COMPLETED)
    assert lifecycle.renew(lease)


def test_drain_rejects_new_work_but_waits_for_in_flight_work() -> None:
    lifecycle = WorkerLifecycle(StatusService(), idle_seconds=100)
    assert lifecycle.acquire()
    assert lifecycle.begin_request()
    lifecycle.drain()
    assert not lifecycle.begin_request()
    assert lifecycle.acquire() is None
    assert not lifecycle.should_stop()
    lifecycle.end_request()
    assert lifecycle.should_stop()


def test_queued_work_blocks_reuse_and_shutdown() -> None:
    queued = [True]
    lifecycle = WorkerLifecycle(
        StatusService(),
        idle_seconds=1,
        extra_activity=lambda: (queued[0], 0),
    )
    assert lifecycle.acquire() is None
    assert not lifecycle.should_stop(now=lifecycle.last_activity + 2)
    queued[0] = False
    assert lifecycle.acquire()


def test_manual_shutdown_refuses_each_kind_of_work() -> None:
    status = StatusService()
    queued = [False]
    lifecycle = WorkerLifecycle(
        status, idle_seconds=100, extra_activity=lambda: (queued[0], 0)
    )
    lease = lifecycle.acquire()
    assert not lifecycle.request_shutdown()
    assert lifecycle.release(lease)
    assert lifecycle.begin_request()
    assert not lifecycle.request_shutdown()
    lifecycle.end_request()
    queued[0] = True
    assert not lifecycle.request_shutdown()
    queued[0] = False
    status.start_run(RunType.SIMULATION, "nfl", "sim")
    assert not lifecycle.request_shutdown()
    status.end_run("sim", Outcome.COMPLETED)
    assert lifecycle.request_shutdown()
    assert not lifecycle.request_shutdown()
    assert lifecycle.acquire() is None
    assert not lifecycle.begin_request()


def test_manual_shutdown_expires_abandoned_lease(monkeypatch) -> None:
    now = [100.0]
    monkeypatch.setattr("time.monotonic", lambda: now[0])
    lifecycle = WorkerLifecycle(StatusService(), idle_seconds=100, lease_seconds=10)
    assert lifecycle.acquire()
    now[0] += 11
    assert lifecycle.request_shutdown()


def test_manual_shutdown_races_atomically_with_acquisition() -> None:
    def run_round() -> None:
        lifecycle = WorkerLifecycle(StatusService(), idle_seconds=100)
        barrier = threading.Barrier(2)
        results = []

        def reserve() -> None:
            barrier.wait()
            results.append(("lease", lifecycle.acquire()))

        def stop() -> None:
            barrier.wait()
            results.append(("shutdown", lifecycle.request_shutdown()))

        threads = [threading.Thread(target=reserve), threading.Thread(target=stop)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        outcome = dict(results)
        assert bool(outcome["lease"]) != bool(outcome["shutdown"])

    for _ in range(50):
        run_round()


def test_orphaned_startup_reservation_expires(monkeypatch) -> None:
    now = [100.0]
    monkeypatch.setattr("time.monotonic", lambda: now[0])
    lifecycle = WorkerLifecycle(
        StatusService(), idle_seconds=10, startup=True, lease_seconds=1
    )
    now[0] += 121
    assert lifecycle.acquire()


def test_log_offsets_are_bytes_and_hold_incomplete_utf8(tmp_path) -> None:
    path = tmp_path / "log"
    path.write_bytes(b"first \xe2\x82")
    fd = os.open(path, os.O_RDONLY)
    try:
        assert read_log(fd, 0) == ("first ", 6)
        with path.open("ab") as stream:
            stream.write(b"\xac!")
        assert read_log(fd, 6) == ("\u20ac!", 10)
        with pytest.raises(ValueError):
            read_log(fd, 7)
        with pytest.raises(ValueError):
            read_log(fd, 100)
    finally:
        os.close(fd)
