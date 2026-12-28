from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient

from sportsneurd.application.dependencies import ApplicationDependencies
from settings_helpers import make_settings
from sportsneurd.domain.errors import ValidationError
from sportsneurd.main import create_app
from sportsneurd.sports.mlb.module import MLB
from sportsneurd.sports.registry import SportRegistry

CORRELATION_ID = "corr-123"


def _client(tmp_path: Path, models: object | None = None) -> TestClient:
    dependencies = ApplicationDependencies(
        registry=SportRegistry((MLB,)),
        training=SimpleNamespace(),
        models=models or SimpleNamespace(),
        batch=None,
        tournaments=None,
    )
    settings = make_settings(
        resource_root=tmp_path,
        model_root=tmp_path / "models",
    )
    app = create_app(dependencies=dependencies, settings=settings)
    return TestClient(app, raise_server_exceptions=False)


def _assert_error_body(body: dict[str, object]) -> None:
    assert {"code", "message", "correlationId", "details"} <= set(body)
    assert body["correlationId"] == CORRELATION_ID


def test_request_validation_failure_returns_400_with_details_list(
    tmp_path: Path,
) -> None:
    response = _client(tmp_path).post(
        "/mlb/networks",
        json={},
        headers={"X-Correlation-Id": CORRELATION_ID},
    )

    assert response.status_code == 400
    body = response.json()
    _assert_error_body(body)
    assert body["code"] == "invalid_request"
    assert isinstance(body["details"], list)
    assert body["details"]


def test_domain_validation_error_returns_400_with_details_list(
    tmp_path: Path,
) -> None:
    class FailingModels:
        def list_networks(self, sport: str) -> object:
            raise ValidationError("bad input")

    response = _client(tmp_path, FailingModels()).get(
        "/mlb/networks", headers={"X-Correlation-Id": CORRELATION_ID}
    )

    assert response.status_code == 400
    body = response.json()
    _assert_error_body(body)
    assert body["message"] == "bad input"
    assert body["details"] == []


def test_missing_service_returns_404_with_details_list(tmp_path: Path) -> None:
    response = _client(tmp_path).post(
        "/mlb/simulations",
        json={"networkIds": [str(uuid4())], "tournamentYear": 2024},
        headers={"X-Correlation-Id": CORRELATION_ID},
    )

    assert response.status_code == 404
    body = response.json()
    _assert_error_body(body)
    assert body["code"] == "not_found"


def test_unexpected_error_returns_500_without_leaking_detail(tmp_path: Path) -> None:
    class BrokenModels:
        def list_networks(self, sport: str) -> object:
            raise RuntimeError("secret internal detail")

    response = _client(tmp_path, BrokenModels()).get(
        "/mlb/networks", headers={"X-Correlation-Id": CORRELATION_ID}
    )

    assert response.status_code == 500
    body = response.json()
    _assert_error_body(body)
    assert body["code"] == "internal_error"
    assert body["message"] == "internal server error"
    assert "secret internal detail" not in response.text
    assert body["details"] == []
