from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from sportsneurd.application.dependencies import ApplicationDependencies
from sportsneurd.config import AppSettings
from sportsneurd.main import create_app
from sportsneurd.sports.registry import SportRegistry
from settings_helpers import make_settings, seeded_values

ALLOWED = "http://localhost:3000"


def _client(tmp_path: Path, **settings_overrides) -> TestClient:
    dependencies = ApplicationDependencies(
        registry=SportRegistry(()),
        training=SimpleNamespace(),
        models=SimpleNamespace(),
        batch=SimpleNamespace(),
        tournaments=SimpleNamespace(),
        evaluation=SimpleNamespace(),
    )
    settings = make_settings(
        resource_root=tmp_path,
        **settings_overrides,
    )
    return TestClient(create_app(settings, dependencies))


def _preflight(client: TestClient, origin: str):
    return client.options(
        "/ncaabb/networks",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )


def test_seeded_allowed_origin_is_next_dev_server() -> None:
    assert make_settings().cors_allowed_origins == [ALLOWED]


def test_allowed_origins_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "SPORTSNEURD_CORS_ALLOWED_ORIGINS", '["http://a.test", "http://b.test"]'
    )
    settings = AppSettings(
        _env_file=None, **seeded_values(exclude=["cors_allowed_origins"])
    )
    assert settings.cors_allowed_origins == [
        "http://a.test",
        "http://b.test",
    ]


def test_preflight_from_allowed_origin_returns_cors_headers(tmp_path: Path) -> None:
    response = _preflight(_client(tmp_path), ALLOWED)

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ALLOWED
    methods = {
        item.strip()
        for item in response.headers["access-control-allow-methods"].split(",")
    }
    assert {"GET", "POST", "OPTIONS"} <= methods
    allowed_headers = {
        item.strip().lower()
        for item in response.headers["access-control-allow-headers"].split(",")
    }
    assert "content-type" in allowed_headers


def test_preflight_allows_put_for_admin_settings(tmp_path: Path) -> None:
    response = _client(tmp_path).options(
        "/admin/settings/SPORTSNEURD_PORT_START",
        headers={
            "Origin": ALLOWED,
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ALLOWED
    assert "PUT" in response.headers["access-control-allow-methods"]


def test_actual_response_from_allowed_origin_exposes_networks_used_header(
    tmp_path: Path,
) -> None:
    response = _client(tmp_path).get("/", headers={"Origin": ALLOWED})

    exposed = {
        item.strip().lower()
        for item in response.headers["access-control-expose-headers"].split(",")
    }
    assert "x-networks-used" in exposed


def test_preflight_from_unlisted_origin_has_no_allow_origin_header(
    tmp_path: Path,
) -> None:
    response = _preflight(_client(tmp_path), "http://evil.example")

    assert "access-control-allow-origin" not in response.headers


def test_configured_origin_list_replaces_default(tmp_path: Path) -> None:
    client = _client(tmp_path, cors_allowed_origins=["http://ops.test"])

    assert _preflight(client, "http://ops.test").headers[
        "access-control-allow-origin"
    ] == ("http://ops.test")
    assert "access-control-allow-origin" not in _preflight(client, ALLOWED).headers
