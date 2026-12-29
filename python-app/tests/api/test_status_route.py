from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from sportsneurd.application.dependencies import ApplicationDependencies
from settings_helpers import make_settings
from sportsneurd.main import create_app
from sportsneurd.sports.registry import SportRegistry
from sportsneurd.status import Outcome, Progress, RunType, StatusService

RUN_KEYS = {
    "state",
    "runType",
    "sport",
    "correlationId",
    "startedAtMillis",
    "endedAtMillis",
    "activity",
    "progress",
    "outcome",
    "savedNetworks",
    "requestBody",
    "dataLocations",
    "result",
    "estimatedRemainingSeconds",
}


def _client(tmp_path: Path, status: StatusService) -> TestClient:
    dependencies = ApplicationDependencies(
        registry=SportRegistry(()),
        training=SimpleNamespace(),
        models=SimpleNamespace(),
        status=status,
    )
    settings = make_settings(resource_root=tmp_path)
    return TestClient(create_app(settings, dependencies))


def test_status_without_runs_returns_port_and_empty_run_list(tmp_path: Path) -> None:
    response = _client(tmp_path, StatusService()).get("/status")

    assert response.status_code == 200
    body = response.json()
    assert body["port"] is None
    assert body["runs"] == []
    assert isinstance(body["startedAtMillis"], int)


def test_status_reports_bound_port(tmp_path: Path) -> None:
    status = StatusService()
    status.bind_port(8290)

    body = _client(tmp_path, status).get("/status").json()

    assert body["port"] == 8290
    assert body["runs"] == []


def test_status_during_run_reports_run_fields(tmp_path: Path) -> None:
    status = StatusService()
    status.bind_port(8287)
    status.start_run(RunType.BATCH_TRAINING, "nfl", "corr-1")
    status.set_activity("corr-1", "training", Progress(2, 5), 123.5)

    body = _client(tmp_path, status).get("/status").json()

    assert body["port"] == 8287
    assert len(body["runs"]) == 1
    run = body["runs"][0]
    assert set(run) == RUN_KEYS
    assert run["estimatedRemainingSeconds"] == 123.5
    assert run["state"] == "RUNNING"
    assert run["runType"] == "BATCH_TRAINING"
    assert run["sport"] == "nfl"
    assert run["correlationId"] == "corr-1"
    assert run["startedAtMillis"] is not None
    assert run["endedAtMillis"] is None
    assert run["activity"] == "training"
    assert run["progress"] == {"current": 2, "total": 5, "percent": 40.0}
    assert run["outcome"] is None


def test_status_keeps_finished_runs_with_outcome(tmp_path: Path) -> None:
    status = StatusService()
    status.start_run(RunType.SIMULATION, "mlb", "corr-2")
    status.end_run("corr-2", Outcome.FAILED)

    body = _client(tmp_path, status).get("/status").json()

    run = body["runs"][0]
    assert run["state"] == "IDLE"
    assert run["runType"] == "SIMULATION"
    assert run["sport"] == "mlb"
    assert run["endedAtMillis"] is not None
    assert run["outcome"] == "FAILED"


def test_shutdown_is_refused_while_a_run_is_active(tmp_path: Path, monkeypatch) -> None:
    import os

    signalled: list[tuple[int, int]] = []
    monkeypatch.setattr(os, "kill", lambda pid, sig: signalled.append((pid, sig)))
    status = StatusService()
    status.start_run(RunType.SINGLE_TRAINING, "mlb", "run-1")

    response = _client(tmp_path, status).post("/status/shutdown")

    assert response.status_code == 409
    assert response.json()["code"] == "conflict"
    assert signalled == []


def test_shutdown_signals_process_when_all_runs_are_idle(
    tmp_path: Path, monkeypatch
) -> None:
    import os
    import signal

    signalled: list[tuple[int, int]] = []
    monkeypatch.setattr(os, "kill", lambda pid, sig: signalled.append((pid, sig)))
    status = StatusService()
    status.start_run(RunType.SINGLE_TRAINING, "mlb", "run-1")
    status.end_run("run-1", Outcome.COMPLETED)

    response = _client(tmp_path, status).post("/status/shutdown")

    assert response.status_code == 202
    assert signalled == [(os.getpid(), signal.SIGINT)]


def test_dismiss_removes_finished_run_and_its_result(tmp_path: Path) -> None:
    status = StatusService()
    status.start_run(RunType.SIMULATION, "nfl", "sim-1")
    status.set_result("sim-1", "Rank,Team Name,Tournament Score\n1,A,1.0000")
    status.end_run("sim-1", Outcome.COMPLETED)
    client = _client(tmp_path, status)

    assert client.get("/status").json()["runs"][0]["result"].startswith("Rank,")
    response = client.delete("/status/runs/sim-1")

    assert response.status_code == 204
    assert client.get("/status").json()["runs"] == []


def test_dismiss_is_refused_while_run_is_active(tmp_path: Path) -> None:
    status = StatusService()
    status.start_run(RunType.SIMULATION, "nfl", "sim-1")

    response = _client(tmp_path, status).delete("/status/runs/sim-1")

    assert response.status_code == 409
    assert len(status.snapshot().runs) == 1


def test_dismiss_unknown_run_returns_404(tmp_path: Path) -> None:
    response = _client(tmp_path, StatusService()).delete("/status/runs/missing")

    assert response.status_code == 404


def test_cancel_is_refused_when_no_batch_run_is_active(tmp_path: Path) -> None:
    status = StatusService()
    status.start_run(RunType.SIMULATION, "nfl", "sim-1")

    response = _client(tmp_path, status).post("/status/runs/sim-1/cancel")

    assert response.status_code == 409
