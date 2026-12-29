from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient

from sportsneurd.application.batch import BatchService
from sportsneurd.application.dependencies import ApplicationDependencies
from sportsneurd.application.training import TrainingOutcome
from settings_helpers import make_settings
from sportsneurd.domain.metrics import calculate_metrics
from sportsneurd.domain.schemas import SportSchema
from sportsneurd.main import create_app
from sportsneurd.sports.registry import SportRegistry


class _Models:
    def list_networks(self, sport: str):
        return (
            {
                "networkId": "saved",
                "networkSaved": True,
                "yearsToTrainNetwork": [2020, 2021],
                "yearsToEvaluateNetwork": [2024],
            },
        )

    def list_all_networks(self):
        return self.list_networks("")

    def get_network(self, model_id: str, sport: str):
        return None


class _Training:
    def train(self, request, *, request_body=None):
        return SimpleNamespace(status="completed_below_threshold", report=None)


class _Batch:
    def submit(self, request, *, number_of_iterations: int, request_body=None):
        return {
            "batchTrainingRunId": "batch-1",
            "numberOfBatchIterations": number_of_iterations,
        }

    def shutdown(self, timeout_seconds: float = 30.0) -> bool:
        return True


class _Tournaments:
    def years(self, sport: str):
        return (2024,)

    def run(self, sport: str, request):
        return self.run_counted(sport, request)[0]

    def run_counted(self, sport: str, request):
        return (
            "Rank,Team Name,Tournament Score,Average Tournament Score\n"
            "1,Alpha,1.0000,1.0000\n",
            1,
        )


class _Evaluation:
    def evaluate(self, sport: str, model_id: str, evaluation_year: int):
        return {"networkId": model_id, "evaluationYear": evaluation_year}


def _client(tmp_path: Path, training=None) -> TestClient:
    schemas = tuple(
        SportSchema(
            sport_id=sport,
            display_name=sport,
            feature_schema_version=f"{sport}-v1",
            feature_names=("x",),
            output_classes=(0, 1),
            season_years=(2020, 2021, 2024),
            training_years=(2020, 2021),
        )
        for sport in ("NCAABB", "mlb")
    )
    registry = SportRegistry(schemas)
    dependencies = ApplicationDependencies(
        registry=registry,
        training=_Training(),
        models=_Models(),
        batch=BatchService(training=training) if training is not None else _Batch(),
        tournaments=_Tournaments(),
        evaluation=_Evaluation(),
    )
    settings = make_settings(resource_root=tmp_path)
    return TestClient(create_app(settings, dependencies))


def test_sport_routes_cover_years_batch_simulation_and_evaluation(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    network_id = str(uuid4())
    with client:
        assert client.get("/ncaabb/trainingYears").json() == [2020, 2021]
        assert client.get("/mlb/tournamentYears").json() == [2024]
        assert client.get(f"/ncaabb/networks/{network_id}").json() is None

        batch = client.post(
            "/ncaabb/networks/batch",
            json={
                "yearsToTrainNetwork": [2020],
                "yearsToEvaluateNetwork": [2021],
                "networkStructureAlgorithm": "HOUR_GLASS",
                "numberOfHiddenLayers": 3,
                "numberOfBatchIterations": 2,
            },
        )
        assert batch.status_code == 202
        assert batch.json()["batchTrainingRunId"] == "batch-1"

        simulation = client.post(
            "/mlb/simulations",
            json={"tournamentYear": 2024},
        )
        assert simulation.status_code == 200
        assert simulation.headers["content-type"] == "text/plain; charset=utf-8"
        assert simulation.text.endswith("1,Alpha,1.0000,1.0000\n")
        assert simulation.headers["x-networks-used"] == "1"

        evaluation = client.get(f"/ncaabb/evaluate/networks/{network_id}/2021")
        assert evaluation.json() == {
            "networkId": network_id,
            "evaluationYear": 2021,
        }


def test_batch_endpoint_accepts_before_training_finishes(tmp_path: Path) -> None:
    class _BlockingTraining:
        def __init__(self) -> None:
            self.started = Event()
            self.release = Event()

        def train(
            self, request, cancellation=None, *, correlation_id=None, batch=False
        ):
            self.started.set()
            if not self.release.wait(timeout=10):
                raise TimeoutError("test training was not released")
            return TrainingOutcome(
                "completed_below_threshold",
                str(uuid4()),
                None,
                None,
                1,
                "maximum_epochs_reached",
                (1, 2, 2),
                calculate_metrics([0, 1], [[1, 0], [0, 1]], (0, 1)),
                0.25,
                (0, 1),
            )

    training = _BlockingTraining()
    client = _client(tmp_path, training)
    with client, ThreadPoolExecutor(max_workers=1) as executor:
        try:
            response_future = executor.submit(
                client.post,
                "/ncaabb/networks/batch",
                json={
                    "yearsToTrainNetwork": [2020],
                    "yearsToEvaluateNetwork": [2021],
                    "networkStructureAlgorithm": "USER_DEFINED",
                    "networkLayout": "1x2x2",
                    "numberOfBatchIterations": 1,
                },
            )
            assert training.started.wait(timeout=3)
            response = response_future.result(timeout=3)
            assert response.status_code == 202
            assert set(response.json()) == {
                "networkType",
                "numberOfBatchIterations",
                "batchTrainingRunId",
            }
        finally:
            training.release.set()


def test_network_summary_route_is_not_parsed_as_a_network_id(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        for sport in ("ncaabb", "mlb"):
            response = client.get(f"/{sport}/networks/summary")
            assert response.status_code == 200
            body = response.json()
            assert body["sport"].casefold() == sport
            assert body["totalNetworks"] == 1
            assert body["networksByTrainingYear"] == [
                {"year": 2020, "networkCount": 1},
                {"year": 2021, "networkCount": 1},
            ]
            assert body["networksByTrainingYears"] == [
                {"years": [2020, 2021], "networkCount": 1}
            ]
            assert body["networksByEvaluationYears"] == [
                {"years": [2024], "networkCount": 1}
            ]
        assert client.get("/ncaabb/networks/summary?x=1").status_code == 400
