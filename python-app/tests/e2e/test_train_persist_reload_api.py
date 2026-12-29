from pathlib import Path

from fastapi.testclient import TestClient

from sportsneurd.adapters.keras_backend import KerasBackend
from sportsneurd.adapters.model_repository import FilesystemModelRepository
from sportsneurd.api.sports import create_sport_router
from sportsneurd.application.dependencies import ApplicationDependencies
from sportsneurd.application.evaluation import EvaluationService
from sportsneurd.application.tournament import TournamentService
from sportsneurd.application.training import TrainingService
from settings_helpers import make_settings
from sportsneurd.domain.datasets import TrainingDataset
from sportsneurd.domain.models import SeasonData
from sportsneurd.domain.schemas import SportSchema
from sportsneurd.main import create_app
from sportsneurd.sports.registry import SportRegistry


class _SyntheticData:
    def build(self, sport: str, years: tuple[int, ...]) -> TrainingDataset:
        return TrainingDataset(((0.0, 0.0), (1.0, 1.0)), (0, 1))

    def load_tournament_season(self, sport: str, year: int):
        return {
            "Alpha": SeasonData(sport, year, "Alpha", (0.0, 0.0)),
            "Beta": SeasonData(sport, year, "Beta", (1.0, 1.0)),
        }


def test_synthetic_training_persists_and_reloads_after_application_restart(
    tmp_path: Path,
) -> None:
    schema = SportSchema(
        sport_id="synthetic",
        display_name="Synthetic",
        feature_schema_version="synthetic-e2e-v1",
        feature_names=("left", "right"),
        output_classes=(0, 1),
        season_years=(2020, 2021, 2022),
        training_years=(2020, 2021),
    )
    registry = SportRegistry((schema,))
    backend = KerasBackend(deterministic=True)
    model_root = tmp_path / "Networks"
    models = FilesystemModelRepository(model_root, backend)
    data = _SyntheticData()
    training = TrainingService(
        registry=registry,
        data=data,
        backend=backend,
        models=models,
    )
    evaluation = EvaluationService(
        registry=registry,
        data=data,
        models=models,
        backend=backend,
    )
    tournaments = TournamentService(
        registry=registry,
        data=data,
        models=models,
        backend=backend,
        available_tournament_years=lambda sport: (2022,),
    )
    dependencies = ApplicationDependencies(
        registry=registry,
        training=training,
        models=models,
        evaluation=evaluation,
        tournaments=tournaments,
    )
    settings = make_settings(resource_root=tmp_path)
    app = create_app(settings, dependencies)
    app.include_router(create_sport_router("synthetic", dependencies, settings))
    client = TestClient(app)
    with client:
        response = client.post(
            "/synthetic/networks",
            json={
                "yearsToTrainNetwork": [2020],
                "yearsToEvaluateNetwork": [2021],
                "networkStructureAlgorithm": "USER_DEFINED",
                "networkLayout": "2x3x2",
                "numberOfHiddenLayers": 1,
                "maxNumberOfTrainingEpochs": 1,
                "networkEvaluationIndex": 1,
                "maxNetworkError": 1.0,
                "networkPerformanceThreshold": 0,
                "normalizer": "NORMALIZER_STANDARDIZE",
                "seed": 7,
            },
        )
        network = response.json()
        simulation = client.post(
            "/synthetic/simulations",
            json={"networkIds": [network["networkId"]], "tournamentYear": 2022},
        )
    assert response.status_code == 200
    assert network["networkSaved"] is True
    assert simulation.status_code == 200
    assert simulation.text.startswith(
        "Rank,Team Name,Tournament Score,Average Tournament Score\n"
    )
    assert "Alpha" in simulation.text and "Beta" in simulation.text
    model_id = network["networkId"]

    restarted_models = FilesystemModelRepository(model_root, KerasBackend())
    loaded = restarted_models.load(model_id, "synthetic", schema)
    predictions = KerasBackend().predict_scores(
        loaded.model, loaded.preprocessor.transform([[0.5, 0.5]])
    )
    assert predictions.shape == (1, 2)
    assert restarted_models.get_network(model_id, "synthetic") is not None
    restarted_evaluation = EvaluationService(
        registry=registry,
        data=data,
        models=restarted_models,
        backend=KerasBackend(),
    )
    result = restarted_evaluation.evaluate("synthetic", model_id, 2021)
    assert result["networkSaved"] is True
