from pathlib import Path

import pytest

from sportsneurd.settings_store import SettingsStore, seed_default_settings


@pytest.fixture(autouse=True)
def integration_settings_db(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Path:
    path = tmp_path_factory.mktemp("settings") / "settings.db"
    store = SettingsStore(path)
    seed_default_settings(store)
    store.put("SPORTSNEURD_THEODDSAPI_KEY", "integration-odds-key")
    store.put("BALLDONTLIE_API_TOKEN", "integration-token")
    monkeypatch.setenv("SPORTSNEURD_SETTINGS_DB", str(path))
    return path
