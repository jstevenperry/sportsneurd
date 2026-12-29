"""API tests for the ADMIN settings endpoints."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from sportsneurd.api.settings_admin import create_settings_router
from sportsneurd.settings_store import SettingsStore, seed_default_settings


def _client(tmp_path: Path, environ: dict[str, str]) -> TestClient:
    store = SettingsStore(tmp_path / "settings.db")
    seed_default_settings(store)
    app = FastAPI()
    app.include_router(create_settings_router(store, environ))
    return TestClient(app)


def test_list_settings_reports_source_for_each_row(tmp_path: Path) -> None:
    client = _client(tmp_path, {})

    response = client.get("/admin/settings")

    assert response.status_code == 200
    rows = {row["key"]: row for row in response.json()["settings"]}
    assert rows["SPORTSNEURD_PORT_START"]["source"] == "database"


def test_put_setting_saves_value_and_returns_updated_row(tmp_path: Path) -> None:
    client = _client(tmp_path, {})

    response = client.put(
        "/admin/settings/SPORTSNEURD_PORT_START", json={"value": "8300"}
    )

    assert response.status_code == 200
    row = response.json()["setting"]
    assert row["key"] == "SPORTSNEURD_PORT_START"
    assert row["value"] == "8300"
    assert row["source"] == "database"


def test_put_invalid_value_returns_422_with_code(tmp_path: Path) -> None:
    client = _client(tmp_path, {})

    response = client.put(
        "/admin/settings/SPORTSNEURD_PORT_START", json={"value": "not-a-number"}
    )

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_setting"


def test_put_unknown_key_returns_422(tmp_path: Path) -> None:
    client = _client(tmp_path, {})

    response = client.put("/admin/settings/no_such_key", json={"value": "x"})

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_setting"


def test_put_secret_on_empty_database_succeeds(tmp_path: Path) -> None:
    client = _client(tmp_path, {})

    response = client.put(
        "/admin/settings/SPORTSNEURD_THEODDSAPI_KEY", json={"value": "abc"}
    )

    assert response.status_code == 200
    assert response.json()["setting"]["source"] == "database"


def test_list_reports_environment_source_for_launch_variable(tmp_path: Path) -> None:
    client = _client(tmp_path, {"SPORTSNEURD_PORT_START": "8250"})

    response = client.get("/admin/settings")

    rows = {row["key"]: row for row in response.json()["settings"]}
    assert rows["SPORTSNEURD_PORT_START"]["source"] == "environment"
    assert rows["SPORTSNEURD_PORT_START"]["value"] == "8250"
