from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sportsneurd.application.dependencies import ApplicationDependencies
from settings_helpers import make_settings
from sportsneurd.main import create_app
from sportsneurd.sports.mlb.module import MLB
from sportsneurd.sports.registry import SportRegistry


def _client(tmp_path: Path) -> TestClient:
    dependencies = ApplicationDependencies(
        registry=SportRegistry((MLB,)),
        training=SimpleNamespace(),
        models=SimpleNamespace(),
    )
    settings = make_settings(
        resource_root=tmp_path,
        model_root=tmp_path / "models",
    )
    return TestClient(create_app(dependencies=dependencies, settings=settings))


def _body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "yearsToTrainNetwork": [2020],
        "yearsToEvaluateNetwork": [2021],
        "networkStructureAlgorithm": "TAPERED_TREE",
        "numberOfHiddenLayers": 3,
    }
    body.update(overrides)
    return body


@pytest.mark.parametrize(
    ("alias", "bad_value"),
    [
        ("normalizer", "NORMALIZER_UNKNOWN"),
        ("activationFunction", "NOT_AN_ACTIVATION"),
        ("outputLayerActivation", "RELU"),
        ("outputLayerLossFunction", "MSE"),
        ("lossFunction", "MSE"),
        ("updater", "NOT_AN_OPTIMIZER"),
        ("weightInit", "NOT_AN_INITIALIZER"),
    ],
)
def test_bad_enum_value_returns_400_with_details(
    tmp_path: Path, alias: str, bad_value: str
) -> None:
    response = _client(tmp_path).post("/mlb/networks", json=_body(**{alias: bad_value}))

    assert response.status_code == 400
    payload = response.json()
    assert payload["code"] == "invalid_request"
    assert any(alias in detail["field"] for detail in payload["details"])


def test_bad_network_structure_algorithm_returns_400(tmp_path: Path) -> None:
    response = _client(tmp_path).post(
        "/mlb/networks", json=_body(networkStructureAlgorithm="RANDOM_WALK")
    )

    assert response.status_code == 400
    assert response.json()["details"]


def test_bad_enum_value_on_batch_route_returns_400(tmp_path: Path) -> None:
    response = _client(tmp_path).post(
        "/mlb/networks/batch",
        json=_body(numberOfBatchIterations=2, normalizer="NORMALIZER_UNKNOWN"),
    )

    assert response.status_code == 400
    assert response.json()["details"]
