from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from sportsneurd.adapters.keras_backend import _ACTIVATIONS, _INITIALIZERS
from sportsneurd.api.sports import (
    BatchRequestDto,
    SimulationRequestDto,
    TrainingRequestDto,
)
from sportsneurd.application.dependencies import ApplicationDependencies
from settings_helpers import make_settings
from sportsneurd.main import create_app
from sportsneurd.sports.mlb.module import MLB
from sportsneurd.sports.registry import SportRegistry

FIELD_KEYS = {"name", "alias", "type", "required", "default", "choices"}

ALLOWED_CHOICES = {
    "normalizer": [
        "NORMALIZER_STANDARDIZE",
        "NORMALIZER_ZERO_TO_ONE",
        "NORMALIZER_NEGATIVE_ONE_TO_ONE",
    ],
    "activation": sorted(_ACTIVATIONS),
    "output_activation": ["SOFTMAX"],
    "loss": ["SPARSE_MCXENT"],
    "general_loss": ["SPARSE_MCXENT"],
    "optimizer": [
        "ADA_DELTA",
        "ADA_GRAD",
        "ADAM",
        "ADA_MAX",
        "AMS_GRAD",
        "NADAM",
        "RMS_PROP",
        "SGD",
    ],
    "initializer": sorted(_INITIALIZERS),
    "network_structure_algorithm": [
        "HOUR_GLASS",
        "TAPERED_TREE",
        "USER_DEFINED",
        "USER_DEFINED_RAND",
    ],
}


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
    app = create_app(dependencies=dependencies, settings=settings)
    return TestClient(app)


def _fields(payload: dict[str, object]) -> dict[str, dict[str, object]]:
    fields = payload["fields"]
    assert isinstance(fields, list)
    return {str(field["name"]): field for field in fields}


def test_metadata_returns_fields_list_with_required_keys(tmp_path: Path) -> None:
    response = _client(tmp_path).get("/mlb/networks/metadata")

    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"fields"}
    assert payload["fields"]
    for field in payload["fields"]:
        assert set(field) == FIELD_KEYS


def test_metadata_describes_camel_case_aliases_and_required_fields(
    tmp_path: Path,
) -> None:
    response = _client(tmp_path).get("/mlb/networks/metadata")

    fields = _fields(response.json())
    years = fields["years_to_train"]
    assert years["alias"] == "yearsToTrainNetwork"
    assert years["required"] is True
    assert years["default"] is None

    assert fields["max_epochs"]["alias"] == "maxNumberOfTrainingEpochs"
    assert fields["max_epochs"]["required"] is False
    assert fields["max_epochs"]["default"] == 1000


def test_metadata_includes_batch_only_field(tmp_path: Path) -> None:
    response = _client(tmp_path).get("/mlb/networks/metadata")

    fields = _fields(response.json())
    batch_field = fields["number_of_batch_iterations"]
    assert batch_field["alias"] == "numberOfBatchIterations"
    assert batch_field["required"] is True


def test_metadata_is_generated_from_request_dtos(tmp_path: Path) -> None:
    response = _client(tmp_path).get("/mlb/networks/metadata")

    names = [str(field["name"]) for field in response.json()["fields"]]
    expected = (
        set(TrainingRequestDto.model_fields)
        | set(BatchRequestDto.model_fields)
        | set(SimulationRequestDto.model_fields)
    )
    assert set(names) == expected
    assert len(names) == len(set(names))


def test_metadata_includes_simulation_fields(tmp_path: Path) -> None:
    response = _client(tmp_path).get("/mlb/networks/metadata")

    fields = _fields(response.json())
    assert "network_ids" not in fields

    tournament_year = fields["tournament_year"]
    assert tournament_year["alias"] == "tournamentYear"
    assert tournament_year["type"] == "integer"
    assert tournament_year["required"] is True


def test_metadata_lists_choices_for_enumerated_fields(tmp_path: Path) -> None:
    response = _client(tmp_path).get("/mlb/networks/metadata")

    fields = _fields(response.json())
    for name, expected in ALLOWED_CHOICES.items():
        assert fields[name]["choices"] == expected, name


def test_metadata_choices_are_null_for_free_fields(tmp_path: Path) -> None:
    response = _client(tmp_path).get("/mlb/networks/metadata")

    fields = _fields(response.json())
    assert fields["max_epochs"]["choices"] is None
    assert fields["years_to_train"]["choices"] is None


def test_metadata_choices_defaults_are_members_of_choices(tmp_path: Path) -> None:
    response = _client(tmp_path).get("/mlb/networks/metadata")

    fields = _fields(response.json())
    for name, field in fields.items():
        if field["choices"] is not None and field["default"] is not None:
            assert field["default"] in field["choices"], name


def test_metadata_exposes_training_form_defaults(tmp_path: Path) -> None:
    response = _client(tmp_path).get("/mlb/networks/metadata")

    fields = _fields(response.json())
    assert fields["l2"]["default"] == 0.001
    assert fields["max_network_error"]["default"] == 0.02
    assert fields["network_performance_threshold"]["default"] == 51
    assert "network_threshold" not in fields


def test_metadata_route_is_not_parsed_as_network_id(tmp_path: Path) -> None:
    response = _client(tmp_path).get("/mlb/networks/metadata")

    assert response.status_code == 200
    assert "fields" in response.json()
