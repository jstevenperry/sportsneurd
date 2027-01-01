from pathlib import Path

import pytest

from sportsneurd.settings_store import (
    LiveSettings,
    SettingInvalidError,
    SettingMissingError,
    SettingsStore,
    admin_setting_rows,
    default_settings_db_path,
    load_app_settings,
    resolve_setting,
    secret_source,
    seed_default_settings,
    set_admin_setting,
    update_admin_setting,
)


def seeded_store(path: Path) -> SettingsStore:
    store = SettingsStore(path)
    seed_default_settings(store)
    return store


def test_seed_writes_missing_defaults_and_keeps_existing_values(
    tmp_path: Path,
) -> None:
    store = SettingsStore(tmp_path / "settings.db")
    store.put("SPORTSNEURD_SIMULATION_WORKERS", "8")

    seed_default_settings(store)

    assert store.get("SPORTSNEURD_SIMULATION_WORKERS") == "8"
    assert store.get("SPORTSNEURD_PORT_START") == "8287"
    assert store.get("BALLDONTLIE_REQUEST_INTERVAL_SECONDS") == "15.0"


def test_startup_fails_naming_every_unresolvable_setting(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.db")

    with pytest.raises(SettingMissingError) as error:
        load_app_settings(store, environ={})

    assert "SPORTSNEURD_PORT_START" in str(error.value)
    assert "BALLDONTLIE_REQUEST_INTERVAL_SECONDS" in str(error.value)


def test_startup_requires_api_keys_when_asked(tmp_path: Path) -> None:
    store = seeded_store(tmp_path / "settings.db")

    assert load_app_settings(store, environ={}).simulation_workers == 4
    with pytest.raises(SettingMissingError) as error:
        load_app_settings(store, environ={}, require_secrets=True)

    assert "SPORTSNEURD_THEODDSAPI_KEY" in str(error.value)
    assert "BALLDONTLIE_API_TOKEN" in str(error.value)


def test_balldontlie_interval_resolves_from_database_and_is_listed_on_admin(
    tmp_path: Path,
) -> None:
    store = seeded_store(tmp_path / "settings.db")
    store.put("BALLDONTLIE_REQUEST_INTERVAL_SECONDS", "4.5")

    settings = load_app_settings(store, environ=SECRETS)
    rows = {row["key"]: row for row in admin_setting_rows(store, environ=SECRETS)}

    assert settings.balldontlie_request_interval_seconds == 4.5
    assert rows["BALLDONTLIE_REQUEST_INTERVAL_SECONDS"]["source"] == "database"
    assert rows["BALLDONTLIE_REQUEST_INTERVAL_SECONDS"]["value"] == "4.5"


def test_ncaabb_interval_resolves_from_database_and_is_listed_on_admin(
    tmp_path: Path,
) -> None:
    store = seeded_store(tmp_path / "settings.db")
    store.put("BALLDONTLIE_NCAABB_REQUEST_INTERVAL_SECONDS", "2.0")

    settings = load_app_settings(store, environ=SECRETS)
    rows = {row["key"]: row for row in admin_setting_rows(store, environ=SECRETS)}

    assert settings.balldontlie_ncaabb_request_interval_seconds == 2.0
    assert rows["BALLDONTLIE_NCAABB_REQUEST_INTERVAL_SECONDS"]["source"] == "database"
    assert (
        rows["BALLDONTLIE_NCAABB_REQUEST_INTERVAL_SECONDS"]["restartRequired"] is True
    )


@pytest.mark.parametrize(
    "key",
    [
        "SPORTSNEURD_WORKER_LEASE_SECONDS",
        "SPORTSNEURD_WORKER_IDLE_MINUTES",
        "SPORTSNEURD_SHUTDOWN_DEADLINE_SECONDS",
        "SPORTSNEURD_PERFORMANCE_THRESHOLD",
        "SPORTSNEURD_SMOOTH_TRAINING_DATA",
        "SPORTSNEURD_SMOOTH_EVALUATION_DATA",
    ],
)
def test_startup_read_settings_are_marked_restart_required(
    tmp_path: Path, key: str
) -> None:
    store = seeded_store(tmp_path / "settings.db")
    rows = {row["key"]: row for row in admin_setting_rows(store, environ=SECRETS)}

    assert rows[key]["restartRequired"] is True


@pytest.mark.parametrize(
    "key",
    [
        "SPORTSNEURD_SIMULATION_WORKERS",
        "SPORTSNEURD_ODDS_SCHEDULE_SPORTS",
        "SPORTSNEURD_DOWNLOAD_SCHEDULE_SPORTS",
    ],
)
def test_live_read_settings_are_not_marked_restart_required(
    tmp_path: Path, key: str
) -> None:
    store = seeded_store(tmp_path / "settings.db")
    rows = {row["key"]: row for row in admin_setting_rows(store, environ=SECRETS)}

    assert rows[key]["restartRequired"] is False


def test_balldontlie_interval_for_sport_uses_ncaabb_setting(tmp_path: Path) -> None:
    from sportsneurd.main import balldontlie_interval_for

    settings = load_app_settings(seeded_store(tmp_path / "settings.db"), SECRETS)
    interval_for = balldontlie_interval_for(settings)

    assert interval_for("NCAABB") == 1.05
    assert interval_for("NBA") == 15.0
    assert interval_for("NFL") == 15.0


def test_default_settings_path_is_application_support(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("SPORTSNEURD_SETTINGS_DB", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))

    assert default_settings_db_path() == (
        tmp_path / "Library" / "Application Support" / "SportsNeurd" / "settings.db"
    )


def test_settings_path_can_be_overridden(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("SPORTSNEURD_SETTINGS_DB", str(tmp_path / "custom.db"))

    assert default_settings_db_path() == tmp_path / "custom.db"


def test_environment_value_wins_over_database(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.db")
    store.put("BALLDONTLIE_API_TOKEN", "from-db")

    value = resolve_setting(
        "BALLDONTLIE_API_TOKEN", store, environ={"BALLDONTLIE_API_TOKEN": "from-env"}
    )

    assert value == "from-env"


def test_database_value_used_when_environment_absent(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.db")
    store.put("SPORTSNEURD_THEODDSAPI_KEY", "from-db")

    assert resolve_setting("SPORTSNEURD_THEODDSAPI_KEY", store, environ={}) == "from-db"


def test_missing_setting_raises_error_naming_the_setting(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.db")

    with pytest.raises(SettingMissingError, match="BALLDONTLIE_API_TOKEN"):
        resolve_setting("BALLDONTLIE_API_TOKEN", store, environ={})


def test_missing_setting_has_no_code_default(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.db")

    with pytest.raises(SettingMissingError, match="SPORTSNEURD_SIMULATION_WORKERS"):
        resolve_setting("SPORTSNEURD_SIMULATION_WORKERS", store, environ={})


def test_admin_change_replaces_value_for_the_session(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.db")
    store.put("SPORTSNEURD_THEODDSAPI_KEY", "old")
    environ = {"SPORTSNEURD_THEODDSAPI_KEY": "from-env"}

    set_admin_setting("SPORTSNEURD_THEODDSAPI_KEY", "new", store, environ=environ)

    assert store.get("SPORTSNEURD_THEODDSAPI_KEY") == "new"
    assert (
        resolve_setting("SPORTSNEURD_THEODDSAPI_KEY", store, environ=environ) == "new"
    )


SECRETS = {
    "SPORTSNEURD_THEODDSAPI_KEY": "odds-key",
    "BALLDONTLIE_API_TOKEN": "bdl-token",
}


def test_list_setting_is_comma_separated(tmp_path: Path) -> None:
    store = seeded_store(tmp_path / "settings.db")
    store.put("SPORTSNEURD_CORS_ALLOWED_ORIGINS", "http://a.test, http://b.test")

    settings = load_app_settings(store, environ=SECRETS)

    assert settings.cors_allowed_origins == ["http://a.test", "http://b.test"]


def test_app_setting_precedence_is_environment_then_database_then_default(
    tmp_path: Path,
) -> None:
    store = seeded_store(tmp_path / "settings.db")
    store.put("SPORTSNEURD_SIMULATION_WORKERS", "8")

    with_env = load_app_settings(
        store, environ={**SECRETS, "SPORTSNEURD_SIMULATION_WORKERS": "6"}
    )
    from_db = load_app_settings(store, environ=SECRETS)
    empty_store = seeded_store(tmp_path / "empty.db")
    from_default = load_app_settings(empty_store, environ=SECRETS)

    assert with_env.simulation_workers == 6
    assert from_db.simulation_workers == 8
    assert from_default.simulation_workers == 4


def test_database_change_is_seen_on_next_load(tmp_path: Path) -> None:
    store = seeded_store(tmp_path / "settings.db")
    store.put("SPORTSNEURD_SIMULATION_WORKERS", "4")
    assert load_app_settings(store, environ=SECRETS).simulation_workers == 4

    store.put("SPORTSNEURD_SIMULATION_WORKERS", "9")

    assert load_app_settings(store, environ=SECRETS).simulation_workers == 9


def test_invalid_value_error_names_the_environment_key(tmp_path: Path) -> None:
    store = seeded_store(tmp_path / "settings.db")
    store.put("SPORTSNEURD_SIMULATION_WORKERS", "0")

    with pytest.raises(SettingInvalidError, match="SPORTSNEURD_SIMULATION_WORKERS"):
        load_app_settings(store, environ=SECRETS)


def test_settings_load_without_api_keys(tmp_path: Path) -> None:
    store = seeded_store(tmp_path / "settings.db")

    assert load_app_settings(store, environ={}).simulation_workers == 4
    assert LiveSettings(store, environ={}).simulation_workers == 4


def test_live_settings_reflect_database_change_on_next_read(tmp_path: Path) -> None:
    store = seeded_store(tmp_path / "settings.db")
    live = LiveSettings(store, environ=SECRETS)
    store.put("SPORTSNEURD_SMOOTH_EVALUATION_DATA", "false")
    assert live.smooth_evaluation_data is False

    store.put("SPORTSNEURD_SMOOTH_EVALUATION_DATA", "true")

    assert live.smooth_evaluation_data is True


def test_secret_source_reads_database_on_each_call(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.db")
    store.put("BALLDONTLIE_API_TOKEN", "first")
    token = secret_source("BALLDONTLIE_API_TOKEN", store, environ={})
    assert token() == "first"

    store.put("BALLDONTLIE_API_TOKEN", "second")

    assert token() == "second"


def test_admin_rows_report_the_source_of_each_value(tmp_path: Path) -> None:
    store = seeded_store(tmp_path / "settings.db")
    store.put("SPORTSNEURD_SIMULATION_WORKERS", "8")
    environ = {**SECRETS, "SPORTSNEURD_BIND_HOST": "0.0.0.0"}

    rows = {row["key"]: row for row in admin_setting_rows(store, environ)}

    assert rows["SPORTSNEURD_BIND_HOST"]["source"] == "environment"
    assert rows["SPORTSNEURD_BIND_HOST"]["value"] == "0.0.0.0"
    assert rows["SPORTSNEURD_SIMULATION_WORKERS"]["source"] == "database"
    assert rows["SPORTSNEURD_SIMULATION_WORKERS"]["value"] == "8"
    assert rows["SPORTSNEURD_PORT_START"]["source"] == "database"
    assert rows["SPORTSNEURD_BIND_HOST"]["restartRequired"] is True
    assert rows["SPORTSNEURD_SIMULATION_WORKERS"]["restartRequired"] is False
    assert rows["BALLDONTLIE_API_TOKEN"]["value"] == "bdl-token"


def test_admin_rows_list_secrets_that_are_not_set(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.db")

    rows = {row["key"]: row for row in admin_setting_rows(store, environ={})}

    assert rows["SPORTSNEURD_THEODDSAPI_KEY"]["source"] is None
    assert rows["SPORTSNEURD_THEODDSAPI_KEY"]["value"] == ""


def test_update_writes_valid_value_to_database(tmp_path: Path) -> None:
    store = seeded_store(tmp_path / "settings.db")
    environ: dict[str, str] = dict(SECRETS)

    update_admin_setting(
        "SPORTSNEURD_CORS_ALLOWED_ORIGINS",
        "http://a.test,http://b.test",
        store,
        environ=environ,
    )

    assert (
        store.get("SPORTSNEURD_CORS_ALLOWED_ORIGINS") == "http://a.test,http://b.test"
    )
    assert environ["SPORTSNEURD_CORS_ALLOWED_ORIGINS"] == "http://a.test,http://b.test"


def test_update_rejects_invalid_value_and_keeps_database(tmp_path: Path) -> None:
    store = seeded_store(tmp_path / "settings.db")
    store.put("SPORTSNEURD_SIMULATION_WORKERS", "8")

    with pytest.raises(SettingInvalidError, match="SPORTSNEURD_SIMULATION_WORKERS"):
        update_admin_setting(
            "SPORTSNEURD_SIMULATION_WORKERS", "0", store, environ=dict(SECRETS)
        )

    assert store.get("SPORTSNEURD_SIMULATION_WORKERS") == "8"


def test_update_rejects_unknown_key(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.db")

    with pytest.raises(SettingInvalidError, match="SPORTSNEURD_NOT_A_SETTING"):
        update_admin_setting("SPORTSNEURD_NOT_A_SETTING", "x", store, environ={})


def test_run_logs_unresolvable_settings_at_error_and_exits(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    import logging

    from sportsneurd import main

    monkeypatch.setenv("SPORTSNEURD_SIMULATION_WORKERS", "0")
    monkeypatch.setenv("SPORTSNEURD_THEODDSAPI_KEY", "odds-key")
    monkeypatch.setenv("BALLDONTLIE_API_TOKEN", "bdl-token")
    monkeypatch.setenv("SPORTSNEURD_SETTINGS_DB", str(tmp_path / "settings.db"))

    with caplog.at_level(logging.ERROR), pytest.raises(SystemExit) as exit_info:
        main.run()

    assert exit_info.value.code == 1
    assert "SPORTSNEURD_SIMULATION_WORKERS" in caplog.text


def test_env_list_accepts_json_and_comma_text(tmp_path: Path) -> None:
    store = seeded_store(tmp_path / "settings.db")
    base = dict(SECRETS)

    json_env = {
        **base,
        "SPORTSNEURD_CORS_ALLOWED_ORIGINS": '["http://a:3000","http://b:3000"]',
    }
    assert load_app_settings(store, json_env).cors_allowed_origins == [
        "http://a:3000",
        "http://b:3000",
    ]

    text_env = {
        **base,
        "SPORTSNEURD_CORS_ALLOWED_ORIGINS": "http://a:3000, http://b:3000",
    }
    assert load_app_settings(store, text_env).cors_allowed_origins == [
        "http://a:3000",
        "http://b:3000",
    ]
