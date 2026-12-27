import csv
import json
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from uuid import UUID

import pytest
import uvicorn
from fastapi.testclient import TestClient

from sportsneurd.main import create_application

REQUEST_PATH = Path(__file__).parent / "requests" / "ncaabb-batch-training.json"
CLIENT_PATH = Path(__file__).parent / "batch_training_client.py"
ENDPOINT = "/ncaabb/networks/batch"


def _write_csv(path: Path, rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        csv.writer(stream).writerows(rows)


def _create_ncaabb_data(root: Path) -> None:
    data_root = root / "NCAABB" / "data"
    _write_csv(data_root / "SeasonData-Alias.csv", [["source", "alias"]])
    files = (
        ("BasicSeasonData.csv", 38),
        ("OpponentSeasonData.csv", 38),
        ("AdvancedSeasonData.csv", 34),
        ("AdvancedOpponentSeasonData.csv", 34),
    )
    for year in (2022, 2023):
        directory = data_root / str(year)
        _write_csv(
            directory / "tournament_participant_all.csv",
            [["team_name", "number_of_victories"]]
            + [[f"Team {label}", str(label)] for label in range(7)],
        )
        for filename, width in files:
            groups, fields = [""] * width, [""] * width
            rows = []
            for label in range(7):
                row = ["0"] * width
                row[1] = f"Team {label}"
                for column in (8, 11, 14, 17, 20):
                    row[column] = ""
                if filename == "OpponentSeasonData.csv" and label == 0:
                    row[22] = ""
                rows.append(row)
            _write_csv(directory / filename, [groups, fields, *rows])
        _write_csv_games(directory, [f"Team {label}" for label in range(7)])


def _write_csv_games(directory: Path, colleges: list[str]) -> None:
    for index, college in enumerate(colleges):
        abbreviation = f"T{index}"
        game = {
            "status_state": "final",
            "home_team": {
                "abbreviation": abbreviation,
                "college": college,
                "full_name": college,
            },
            "visitor_team": {
                "abbreviation": "OPP",
                "college": "Opponent",
                "full_name": "Opponent",
            },
            "home_score": 80,
            "away_score": 70,
        }
        (directory / f"games_{abbreviation}.json").write_text(
            json.dumps({"data": [game]}), encoding="utf-8"
        )


@pytest.fixture
def sample_request() -> dict:
    request = json.loads(REQUEST_PATH.read_text(encoding="utf-8"))
    request.update(
        yearsToTrainNetwork=[2023],
        yearsToEvaluateNetwork=[2022],
        numberOfBatchIterations=2,
        networkStructureAlgorithm="USER_DEFINED",
        networkLayout="66x8x7",
        maxNumberOfTrainingEpochs=1,
        maxNetworkError=1.0,
        networkPerformanceThreshold=0,
        updater="ADA_MAX",
        activationFunction="RELU",
        outputLayerActivation="SOFTMAX",
        l2RegularizationLambda=0.001,
        learningRuleLearningRate=0.005,
        seed=17,
    )
    return request


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / "resources"
    _create_ncaabb_data(root)
    monkeypatch.setenv("SPORTSNEURD_RESOURCE_ROOT", str(root))
    monkeypatch.setenv("SPORTSNEURD_MAX_BATCH_ITERATIONS", "2")
    with TestClient(create_application()) as test_client:
        yield test_client


def _wait_for_batch(client: TestClient, run_id: str) -> dict:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        response = client.get("/status")
        assert response.status_code == 200
        run = next(
            (
                entry
                for entry in response.json()["runs"]
                if entry["correlationId"] == run_id
            ),
            None,
        )
        if run is not None and run["state"] == "IDLE":
            return run
        time.sleep(0.05)
    pytest.fail(f"Batch {run_id} did not finish within 60 seconds")


def test_batch_trains_and_persists_each_ncaabb_network(
    client: TestClient,
    sample_request: dict,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    response = client.post(ENDPOINT, json=sample_request)

    assert response.status_code == 202
    result = response.json()
    assert result["networkType"] == "NCAABB"
    assert result["numberOfBatchIterations"] == 2
    run_id = result["batchTrainingRunId"]
    UUID(run_id)
    run = _wait_for_batch(client, run_id)
    assert run["outcome"] == "COMPLETED"
    assert run["savedNetworks"] == 2
    results = [
        record.getMessage()
        for record in caplog.records
        if record.getMessage().startswith("Batch iteration completed")
        and run_id in record.getMessage()
    ]
    assert len(results) == 2
    assert all(
        "status=persisted" in line
        and "layout=66x8x7" in line
        and "iteration_elapsed_ms=" in line
        and "total_training_elapsed_ms=" in line
        and "it was saved" in line
        and "Training confusion matrix:" not in line
        and "Training: error=" not in line
        and "Evaluation confusion matrix:" in line
        for line in results
    )
    listed = client.get("/ncaabb/networks")
    assert listed.status_code == 200
    model_ids = {network["networkId"] for network in listed.json()}
    assert len(model_ids) == 2
    directory = tmp_path / "resources" / "Networks" / "NCAABB"
    seeds = set()
    for model_id in model_ids:
        UUID(model_id)
        assert (directory / f"{model_id}.model.keras").is_file()
        manifest = json.loads(
            (directory / f"{model_id}.json").read_text(encoding="utf-8")
        )
        assert manifest["modelId"] == model_id
        seeds.add(manifest["seed"])
        assert manifest["correlationId"] == run_id
        assert manifest["trainingYears"] == [2023]
        assert manifest["evaluationYears"] == [2022]
    assert seeds == {18, 19}


@pytest.mark.parametrize(
    ("iterations", "code"),
    [
        (0, "invalid_request"),
        (-1, "invalid_request"),
        (3, "validation_error"),
        (None, "invalid_request"),
    ],
)
def test_batch_rejects_invalid_iteration_counts(
    client: TestClient, sample_request: dict, iterations: int | None, code: str
) -> None:
    if iterations is None:
        del sample_request["numberOfBatchIterations"]
    else:
        sample_request["numberOfBatchIterations"] = iterations
    before = len(client.get("/status").json()["runs"])
    response = client.post(ENDPOINT, json=sample_request)
    assert response.status_code == 400
    assert response.json()["code"] == code
    assert len(client.get("/status").json()["runs"]) == before


def test_batch_records_unsaved_networks_below_threshold(
    client: TestClient, sample_request: dict, caplog: pytest.LogCaptureFixture
) -> None:
    sample_request["maxNetworkError"] = 0
    response = client.post(ENDPOINT, json=sample_request)
    assert response.status_code == 202
    run = _wait_for_batch(client, response.json()["batchTrainingRunId"])
    assert run["outcome"] == "COMPLETED"
    assert run["savedNetworks"] == 0
    results = [
        record.getMessage()
        for record in caplog.records
        if record.getMessage().startswith("Batch iteration completed")
        and response.json()["batchTrainingRunId"] in record.getMessage()
    ]
    assert len(results) == 2
    assert all(
        "status=completed_below_threshold" in line
        and "layout=66x8x7" in line
        and "iteration_elapsed_ms=" in line
        and "total_training_elapsed_ms=" in line
        and "did not reach its training error target" in line
        and "Training confusion matrix:" in line
        and "Training: error=" in line
        and "Evaluation confusion matrix:" not in line
        and "Evaluation: not run." in line
        for line in results
    )
    assert client.get("/ncaabb/networks").json() == []


def test_batch_reports_asynchronous_training_failure(
    client: TestClient, sample_request: dict
) -> None:
    sample_request["yearsToEvaluateNetwork"] = sample_request["yearsToTrainNetwork"]
    response = client.post(ENDPOINT, json=sample_request)
    assert response.status_code == 202
    run = _wait_for_batch(client, response.json()["batchTrainingRunId"])
    assert run["outcome"] == "FAILED"
    assert run["savedNetworks"] == 0
    assert client.get("/ncaabb/networks").json() == []


@pytest.mark.parametrize("failure", [False, True])
def test_batch_client_against_live_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sample_request: dict, failure: bool
) -> None:
    root = tmp_path / "resources"
    _create_ncaabb_data(root)
    monkeypatch.setenv("SPORTSNEURD_RESOURCE_ROOT", str(root))
    if failure:
        sample_request["yearsToEvaluateNetwork"] = sample_request["yearsToTrainNetwork"]
    request_path = tmp_path / "request.json"
    request_path.write_text(json.dumps(sample_request), encoding="utf-8")
    app = create_application()
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]})
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while (
                not server.started and thread.is_alive() and time.monotonic() < deadline
            ):
                time.sleep(0.01)
            assert server.started, "Local test server failed to start"
            result = subprocess.run(
                [
                    sys.executable,
                    str(CLIENT_PATH),
                    "--base-url",
                    f"http://127.0.0.1:{port}",
                    "--sport",
                    "ncaabb",
                    "--request",
                    str(request_path),
                    "--wait",
                    "--timeout",
                    "30",
                    "--poll-interval",
                    "0.05",
                ],
                capture_output=True,
                text=True,
                timeout=40,
                check=False,
            )
            assert result.returncode == (1 if failure else 0), result.stderr
            assert "HTTP 202" in result.stdout
            assert "Batch training run ID:" in result.stdout
            assert '"state": "IDLE"' in result.stdout
            if failure:
                assert '"outcome": "FAILED"' in result.stdout
                assert "outcome=FAILED" in result.stderr
                assert "Check server logs" in result.stderr
            else:
                assert '"outcome": "COMPLETED"' in result.stdout
                assert "Batch training completed." in result.stdout
                models = list((root / "Networks" / "NCAABB").glob("*.model.keras"))
                assert len(models) == 2
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive(), "Local test server failed to stop"
