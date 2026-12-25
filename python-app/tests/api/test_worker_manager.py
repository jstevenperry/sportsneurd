import asyncio
import contextlib
import os
import signal
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from sportsneurd.application.dependencies import ApplicationDependencies
from sportsneurd.config import AppSettings
from sportsneurd.main import WorkerActivityMiddleware, create_app
from sportsneurd.sports.registry import SportRegistry
from sportsneurd.status import Outcome, RunType, StatusService


def test_worker_status_logs_and_reservation(tmp_path: Path, monkeypatch) -> None:
    log = tmp_path / "log"
    log.write_text("startup \u20ac\n")
    fd = os.open(log, os.O_RDONLY)
    monkeypatch.setenv("SPORTSNEURD_WORKER_TOKEN", "test-token")
    monkeypatch.setenv("SPORTSNEURD_MANAGER_ID", "manager-123")
    monkeypatch.setenv("SPORTSNEURD_WORKER_LOG_FD", str(fd))
    dependencies = ApplicationDependencies(
        registry=SportRegistry(()),
        training=SimpleNamespace(),
        models=SimpleNamespace(),
        status=StatusService(),
    )
    try:
        app = create_app(
            AppSettings(_env_file=None, resource_root=tmp_path), dependencies
        )
        with TestClient(app) as client:
            status = client.get("/status").json()
            assert status["role"] == "worker"
            assert status["managerId"] == "manager-123"
            assert status["pid"] == os.getpid()
            body = client.get("/status/logs?offset=0").json()
            assert body == {"text": "startup \u20ac\n", "offset": 12}
            assert client.get("/status/logs?offset=-1").status_code == 400
            assert client.post("/_worker/acquire").status_code == 403
            headers = {"X-Worker-Token": "test-token"}
            lease = client.post("/_worker/acquire", headers=headers).json()["leaseId"]
            assert client.post("/_worker/acquire", headers=headers).status_code == 409
            assert client.post(
                "/_worker/release", headers=headers, json={"leaseId": "wrong"}
            ).status_code == 409
            assert client.post(
                "/_worker/release", headers=headers, json={"leaseId": lease}
            ).status_code == 200
    finally:
        os.close(fd)


def test_worker_tracks_request_while_body_is_still_arriving(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("SPORTSNEURD_WORKER_TOKEN", "test-token")
    monkeypatch.setenv("SPORTSNEURD_WORKER_LOG_FD", "0")
    dependencies = ApplicationDependencies(
        registry=SportRegistry(()),
        training=SimpleNamespace(),
        models=SimpleNamespace(),
        status=StatusService(),
    )
    app = create_app(AppSettings(_env_file=None, resource_root=tmp_path), dependencies)
    lifecycle = next(
        item.kwargs["lifecycle"]
        for item in app.user_middleware
        if item.cls is WorkerActivityMiddleware
    )
    lease = lifecycle.acquire()
    assert lease is not None

    async def check() -> None:
        reading = asyncio.Event()

        async def receive():
            reading.set()
            await asyncio.Event().wait()

        async def send(message):
            pass

        task = asyncio.create_task(
            app(
                {
                    "type": "http",
                    "method": "POST",
                    "path": "/nfl/networks",
                    "headers": [(b"x-worker-lease", lease.encode())],
                },
                receive,
                send,
            )
        )
        await reading.wait()
        try:
            assert lifecycle.release(lease)
            assert lifecycle.acquire() is None
            assert not lifecycle.request_shutdown()
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        assert lifecycle.acquire() is not None

    asyncio.run(check())


def test_managed_worker_shutdown_requires_idle_and_blocks_new_work(
    tmp_path: Path, monkeypatch
) -> None:
    signalled = []
    monkeypatch.setattr(os, "kill", lambda pid, sig: signalled.append((pid, sig)))
    monkeypatch.setenv("SPORTSNEURD_WORKER_TOKEN", "test-token")
    monkeypatch.setenv("SPORTSNEURD_WORKER_LOG_FD", "0")
    queued = [False]
    status = StatusService()
    dependencies = ApplicationDependencies(
        registry=SportRegistry(()),
        training=SimpleNamespace(),
        models=SimpleNamespace(),
        status=status,
        batch=SimpleNamespace(activity=lambda: (queued[0], 0)),
    )
    app = create_app(AppSettings(_env_file=None, resource_root=tmp_path), dependencies)
    lifecycle = next(
        item.kwargs["lifecycle"]
        for item in app.user_middleware
        if item.cls is WorkerActivityMiddleware
    )
    client = TestClient(app)
    headers = {"X-Worker-Token": "test-token"}
    lease = client.post("/_worker/acquire", headers=headers).json()["leaseId"]
    assert client.post("/status/shutdown").status_code == 409
    assert client.post(
        "/_worker/release", headers=headers, json={"leaseId": lease}
    ).status_code == 200
    assert lifecycle.begin_request()
    assert client.post("/status/shutdown").status_code == 409
    lifecycle.end_request()
    queued[0] = True
    assert client.post("/status/shutdown").status_code == 409
    queued[0] = False
    status.start_run(RunType.SIMULATION, "nfl", "run")
    assert client.post("/status/shutdown").status_code == 409
    status.end_run("run", Outcome.COMPLETED)
    assert signalled == []
    response = client.post("/status/shutdown")
    assert response.status_code == 202
    assert response.json() == {"status": "shutting down"}
    assert signalled == [(os.getpid(), signal.SIGINT)]
    assert client.post("/_worker/acquire", headers=headers).status_code == 409
    assert client.post("/status/shutdown").status_code == 409


def test_manual_process_does_not_expose_manager_routes(tmp_path: Path) -> None:
    dependencies = ApplicationDependencies(
        registry=SportRegistry(()),
        training=SimpleNamespace(),
        models=SimpleNamespace(),
        status=StatusService(),
    )
    client = TestClient(
        create_app(AppSettings(_env_file=None, resource_root=tmp_path), dependencies)
    )
    assert "role" not in client.get("/status").json()
    assert client.post("/manager/workers/acquire").status_code == 404
    assert client.get("/status/logs").status_code == 404
    assert client.get("/status/metrics").status_code == 404
    assert client.post("/nfl/networks", json={}).status_code == 400


def test_worker_metrics_are_available_without_extending_idle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SPORTSNEURD_WORKER_TOKEN", "test-token")
    monkeypatch.setenv("SPORTSNEURD_WORKER_LOG_FD", "0")
    dependencies = ApplicationDependencies(
        registry=SportRegistry(()),
        training=SimpleNamespace(),
        models=SimpleNamespace(),
        status=StatusService(),
    )
    app = create_app(AppSettings(_env_file=None, resource_root=tmp_path), dependencies)
    lifecycle = next(
        item.kwargs["lifecycle"]
        for item in app.user_middleware
        if item.cls is WorkerActivityMiddleware
    )
    before = lifecycle.last_activity
    metrics = TestClient(app).get("/status/metrics")
    assert metrics.status_code == 200
    data = metrics.json()
    assert data["cpuSeconds"] >= 0
    assert data["sampledAt"] > 0
    assert data["cpuCount"] > 0
    assert data["memoryBytes"] > 0
    assert data["systemMemoryBytes"] >= data["memoryBytes"]
    assert data["threads"] > 0
    assert data["uptimeSeconds"] >= 0
    for field in ("diskReadBytes", "diskWriteBytes"):
        assert data[field] is None or data[field] >= 0
        if sys.platform in ("darwin", "linux", "win32"):
            assert isinstance(data[field], int)
    assert lifecycle.last_activity == before


@pytest.mark.parametrize("error_type", [OSError, NotImplementedError])
def test_disk_io_failure_does_not_hide_other_process_metrics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    error_type,
) -> None:
    def fail(_process):
        raise error_type("disk counters unavailable")

    monkeypatch.setattr("sportsneurd.main.read_process_disk_io", fail)
    monkeypatch.setenv("SPORTSNEURD_WORKER_TOKEN", "test-token")
    monkeypatch.setenv("SPORTSNEURD_WORKER_LOG_FD", "0")
    dependencies = ApplicationDependencies(
        registry=SportRegistry(()),
        training=SimpleNamespace(),
        models=SimpleNamespace(),
        status=StatusService(),
    )
    app = create_app(AppSettings(_env_file=None, resource_root=tmp_path), dependencies)

    response = TestClient(app).get("/status/metrics")

    assert response.status_code == 200
    assert response.json()["cpuCount"] > 0
    assert response.json()["diskReadBytes"] is None
    assert response.json()["diskWriteBytes"] is None
    assert "disk counters unavailable" in caplog.text


def test_only_one_manager_per_resource_root(tmp_path: Path) -> None:
    dependencies = ApplicationDependencies(
        registry=SportRegistry(()),
        training=SimpleNamespace(),
        models=SimpleNamespace(),
        status=StatusService(),
    )
    settings = AppSettings(_env_file=None, resource_root=tmp_path, process_manager=True)
    with TestClient(create_app(settings, dependencies)) as first:
        assert first.get("/status").json()["managerId"]
        assert first.get("/status").json()["role"] == "manager"
        assert first.get("/status").json()["pid"] == os.getpid()
        with pytest.raises(RuntimeError, match="manager.*already"):
            with TestClient(create_app(settings, dependencies)):
                pass
    with TestClient(create_app(settings, dependencies)):
        pass


def test_manager_acquire_release_and_renew_contract(
    tmp_path: Path, monkeypatch
) -> None:
    class FakeManager:
        def __init__(self, settings):
            pass

        def acquire(self):
            return 8290, "lease"

        def lease_action(self, port, lease, action):
            return (
                port == 8290 and lease == "lease" and action in ("renew", "release")
            )

    monkeypatch.setattr("sportsneurd.main.ProcessManager", FakeManager)
    dependencies = ApplicationDependencies(
        registry=SportRegistry(()),
        training=SimpleNamespace(),
        models=SimpleNamespace(),
        status=StatusService(),
    )
    settings = AppSettings(
        _env_file=None,
        resource_root=tmp_path,
        process_manager=True,
        worker_lease_seconds=7.5,
    )
    client = TestClient(create_app(settings, dependencies))
    assert client.post("/manager/workers/acquire").json() == {
        "port": 8290,
        "leaseId": "lease",
        "leaseSeconds": 7.5,
    }
    assert client.post("/manager/workers/acquire", json={}).status_code == 200
    assert client.post("/manager/workers/acquire", json={"other": 1}).status_code == 400
    for action in ("release", "renew"):
        url = f"/manager/workers/8290/{action}"
        assert client.post(url, json={"leaseId": "lease"}).status_code == 200
        assert client.post(url, json={"leaseId": "bad"}).status_code == 409
        response = client.post(url, json={"leaseId": "lease", "other": 1})
        assert response.status_code == 400


@pytest.mark.parametrize(
    "path",
    [
        *(f"/{sport}/{suffix}" for sport in ("nfl", "nba", "ncaabb", "cfb", "mlb")
          for suffix in ("networks", "networks/batch", "simulations")),
        "/admin/downloads",
        "/admin/odds/downloads",
    ],
)
def test_worker_run_posts_require_current_lease(
    path: str, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("SPORTSNEURD_WORKER_TOKEN", "test-token")
    monkeypatch.setenv("SPORTSNEURD_WORKER_LOG_FD", "0")
    dependencies = ApplicationDependencies(
        registry=SportRegistry(()),
        training=SimpleNamespace(),
        models=SimpleNamespace(),
        status=StatusService(),
        downloads=SimpleNamespace(),
        odds=SimpleNamespace(),
    )
    client = TestClient(
        create_app(AppSettings(_env_file=None, resource_root=tmp_path), dependencies)
    )
    control = {"X-Worker-Token": "test-token"}
    lease = client.post("/_worker/acquire", headers=control).json()["leaseId"]
    assert client.post(path, json={}).status_code == 409
    response = client.post(path, json={}, headers={"X-Worker-Lease": "wrong"})
    assert response.status_code == 409
    # Correct lease reaches the original endpoint's body/query validation.
    response = client.post(path, json={}, headers={"X-Worker-Lease": lease})
    assert response.status_code == 400
    if path == "/nfl/networks":
        assert client.post(path + "/", json={}).status_code == 409
        response = client.post(
            path,
            json={},
            headers=[("X-Worker-Lease", lease), ("X-Worker-Lease", lease)],
        )
        assert response.status_code == 409
    assert client.post(
        "/_worker/release", headers=control, json={"leaseId": lease}
    ).status_code == 200
    new_lease = client.post("/_worker/acquire", headers=control).json()["leaseId"]
    assert new_lease != lease
    response = client.post(path, json={}, headers={"X-Worker-Lease": lease})
    assert response.status_code == 409


def test_worker_simulation_header_body_cors_and_unprotected_routes(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("SPORTSNEURD_WORKER_TOKEN", "test-token")
    log = (tmp_path / "log").open("w+b")
    monkeypatch.setenv("SPORTSNEURD_WORKER_LOG_FD", str(log.fileno()))
    calls = []
    dependencies = ApplicationDependencies(
        registry=SportRegistry(()),
        training=SimpleNamespace(),
        models=SimpleNamespace(list_networks=lambda _: ()),
        status=StatusService(),
        batch=SimpleNamespace(cancel=lambda _: True),
        tournaments=SimpleNamespace(
            run_counted=lambda sport, body: (calls.append((sport, body)) or "ok", 2),
            cancel=lambda _: False,
        ),
    )
    client = TestClient(
        create_app(AppSettings(_env_file=None, resource_root=tmp_path), dependencies)
    )
    control = {"X-Worker-Token": "test-token"}
    lease = client.post("/_worker/acquire", headers=control).json()["leaseId"]
    origin = "http://localhost:3000"
    response = client.options(
        "/nfl/simulations",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-worker-lease",
        },
    )
    assert response.status_code == 200
    assert "x-worker-lease" in response.headers["access-control-allow-headers"].lower()
    response = client.post(
        "/nfl/simulations",
        json={"tournamentYear": 2026},
        headers={"Origin": origin, "X-Correlation-Id": "request-1"},
    )
    assert response.status_code == 409
    assert response.json() == {
        "code": "conflict",
        "message": "a valid worker lease is required",
        "details": [],
        "correlationId": "request-1",
    }
    assert response.headers["access-control-allow-origin"] == origin
    assert calls == []
    response = client.post(
        "/nfl/simulations",
        json={"tournamentYear": 2026},
        headers={"X-Worker-Lease": lease},
    )
    assert response.text == "ok"
    assert calls == [("nfl", {"networkIds": [], "tournamentYear": 2026})]
    assert client.get("/nfl/networks/metadata").status_code == 200
    assert client.get("/status").status_code == 200
    assert client.get("/status/logs").status_code == 200
    assert client.post("/status/runs/example/cancel").status_code == 202
    assert client.post("/unknown").status_code == 404
    log.close()


def test_worker_polling_ignores_root_path(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SPORTSNEURD_WORKER_TOKEN", "test-token")
    monkeypatch.setenv("SPORTSNEURD_WORKER_LOG_FD", "0")
    dependencies = ApplicationDependencies(
        registry=SportRegistry(()),
        training=SimpleNamespace(),
        models=SimpleNamespace(),
        status=StatusService(),
    )
    app = create_app(AppSettings(_env_file=None, resource_root=tmp_path), dependencies)
    lifecycle = next(
        item.kwargs["lifecycle"]
        for item in app.user_middleware
        if item.cls is WorkerActivityMiddleware
    )
    last_activity = lifecycle.last_activity
    client = TestClient(app, root_path="/prefix")
    assert client.get("/prefix/status").status_code == 200
    assert lifecycle.last_activity == last_activity
    assert client.post("/prefix/nfl/networks", json={}).status_code == 409
    assert client.post(
        "/prefix/_worker/acquire", headers={"X-Worker-Token": "test-token"}
    ).status_code == 200
