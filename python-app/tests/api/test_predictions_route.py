from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from sportsneurd.application.dependencies import ApplicationDependencies
from settings_helpers import make_settings
from sportsneurd.domain.errors import ValidationError
from sportsneurd.main import create_app
from sportsneurd.sports.registry import SportRegistry


def _client(tmp_path: Path, predictions) -> TestClient:
    dependencies = ApplicationDependencies(
        registry=SportRegistry(()),
        training=SimpleNamespace(),
        models=SimpleNamespace(),
        predictions=predictions,
    )
    settings = make_settings(resource_root=tmp_path)
    return TestClient(create_app(settings, dependencies))


def test_schedule_defaults_lookback_to_seven_days(tmp_path: Path) -> None:
    calls = []

    def schedule(sport: str, lookback_days: int) -> dict:
        calls.append((sport, lookback_days))
        return {"tournamentYear": 2026, "recent": [], "upcoming": []}

    response = _client(tmp_path, schedule).get("/nba/predictions/schedule")

    assert response.status_code == 200
    assert response.json()["tournamentYear"] == 2026
    assert calls == [("nba", 7)]


def test_schedule_passes_requested_lookback(tmp_path: Path) -> None:
    calls = []

    def schedule(sport: str, lookback_days: int) -> dict:
        calls.append(lookback_days)
        return {"recent": [], "upcoming": []}

    _client(tmp_path, schedule).get("/nba/predictions/schedule?lookbackDays=30")

    assert calls == [30]


def test_schedule_rejects_unknown_query_parameter(tmp_path: Path) -> None:
    response = _client(tmp_path, lambda s, d: {}).get(
        "/nba/predictions/schedule?days=3"
    )

    assert response.status_code == 400


def test_schedule_maps_validation_error_to_bad_request(tmp_path: Path) -> None:
    def schedule(sport: str, lookback_days: int) -> dict:
        raise ValidationError("lookbackDays reaches before season start")

    response = _client(tmp_path, schedule).get("/nba/predictions/schedule")

    assert response.status_code == 400
    assert "season start" in response.text


@pytest.mark.parametrize("value", ["abc", "1.5"])
def test_schedule_rejects_non_integer_lookback(tmp_path: Path, value: str) -> None:
    response = _client(tmp_path, lambda s, d: {}).get(
        f"/nba/predictions/schedule?lookbackDays={value}"
    )

    assert response.status_code in (400, 422)
