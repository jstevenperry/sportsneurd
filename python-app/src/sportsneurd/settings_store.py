"""SQLite-backed settings with environment-variable precedence."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Callable, Mapping, MutableMapping
from contextlib import AbstractContextManager, closing
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from sportsneurd.config import AppSettings

SETTINGS_DB_ENV = "SPORTSNEURD_SETTINGS_DB"


class SettingMissingError(RuntimeError):
    pass


class SettingInvalidError(RuntimeError):
    pass


ENV_PREFIX = "SPORTSNEURD_"
SECRET_KEYS = ("SPORTSNEURD_THEODDSAPI_KEY", "BALLDONTLIE_API_TOKEN")
COMMA_SEPARATED_FIELDS = frozenset(
    {"cors_allowed_origins", "odds_schedule_sports", "download_schedule_sports"}
)


BALLDONTLIE_INTERVAL_KEY = "BALLDONTLIE_REQUEST_INTERVAL_SECONDS"
BALLDONTLIE_NCAABB_INTERVAL_KEY = "BALLDONTLIE_NCAABB_REQUEST_INTERVAL_SECONDS"
BALLDONTLIE_FIELDS = frozenset(
    {
        "balldontlie_request_interval_seconds",
        "balldontlie_ncaabb_request_interval_seconds",
    }
)

DEFAULT_SETTINGS: dict[str, str] = {
    "SPORTSNEURD_BIND_HOST": "127.0.0.1",
    "SPORTSNEURD_PORT_START": "8287",
    "SPORTSNEURD_PORT_END": "8400",
    "SPORTSNEURD_CORS_ALLOWED_ORIGINS": "http://localhost:3000",
    "SPORTSNEURD_RESOURCE_ROOT": "resources",
    "SPORTSNEURD_ODDS_SCHEDULE_SPORTS": "NBA, NFL, NCAABB",
    "SPORTSNEURD_DOWNLOAD_SCHEDULE_SPORTS": "NBA, NFL, NCAABB",
    "SPORTSNEURD_PERFORMANCE_THRESHOLD": "70.0",
    "SPORTSNEURD_MAX_REQUEST_BODY_BYTES": "1048576",
    "SPORTSNEURD_SHUTDOWN_DEADLINE_SECONDS": "30.0",
    "SPORTSNEURD_BATCH_WORKERS": "1",
    "SPORTSNEURD_SIMULATION_WORKERS": "4",
    "SPORTSNEURD_BATCH_QUEUE_CAPACITY": "10",
    "SPORTSNEURD_MAX_BATCH_ITERATIONS": "10000",
    "SPORTSNEURD_TRAINING_LOG_LEVEL": "INFO",
    "SPORTSNEURD_ACCESS_LOG_LEVEL": "INFO",
    "SPORTSNEURD_TOURNAMENT_DISTANCE_FACTOR": "0.0",
    "SPORTSNEURD_SMOOTH_TRAINING_DATA": "false",
    "SPORTSNEURD_SMOOTH_EVALUATION_DATA": "true",
    "SPORTSNEURD_PROCESS_MANAGER": "false",
    "SPORTSNEURD_WORKER_IDLE_MINUTES": "5",
    "SPORTSNEURD_WORKER_LEASE_SECONDS": "900",
    BALLDONTLIE_INTERVAL_KEY: "15.0",
    BALLDONTLIE_NCAABB_INTERVAL_KEY: "1.05",
}


def seed_default_settings(store: SettingsStore) -> None:
    """Insert each default whose key is missing; existing values are kept."""
    for key, value in DEFAULT_SETTINGS.items():
        if store.get(key) is None:
            store.put(key, value)


def _app_setting_keys() -> dict[str, str]:
    keys = {
        ENV_PREFIX + name.upper(): name
        for name in AppSettings.model_fields
        if name not in BALLDONTLIE_FIELDS
    }
    keys[BALLDONTLIE_INTERVAL_KEY] = "balldontlie_request_interval_seconds"
    keys[BALLDONTLIE_NCAABB_INTERVAL_KEY] = (
        "balldontlie_ncaabb_request_interval_seconds"
    )
    return keys


def _parse_field(name: str, raw: str) -> object:
    if name in COMMA_SEPARATED_FIELDS:
        if raw.lstrip().startswith("["):
            return json.loads(raw)
        return [item.strip() for item in raw.split(",") if item.strip()]
    return raw


def load_app_settings(
    store: SettingsStore,
    environ: Mapping[str, str] = os.environ,
    overrides: Mapping[str, str] | None = None,
    *,
    require_secrets: bool = False,
) -> AppSettings:
    values: dict[str, object] = {}
    missing: list[str] = []
    for key, name in _app_setting_keys().items():
        raw = _resolve_optional(key, store, environ, overrides)
        if raw is None:
            missing.append(key)
        else:
            values[name] = _parse_field(name, raw)
    if require_secrets:
        missing += [
            key
            for key in SECRET_KEYS
            if _resolve_optional(key, store, environ, overrides) is None
        ]
    if missing:
        raise SettingMissingError(
            "required settings are not set: "
            + ", ".join(missing)
            + " (define the environment variables or set them on the ADMIN screen; "
            + f"database: {store.path})"
        )

    try:
        return AppSettings(_env_file=None, **values)
    except ValidationError as error:
        bad = sorted(
            {
                ENV_PREFIX + str(item["loc"][0]).upper()
                for item in error.errors()
                if item["loc"]
            }
        )
        raise SettingInvalidError(
            "invalid settings: " + ", ".join(bad) + f" ({error})"
        ) from error


def _resolve_optional(
    key: str,
    store: SettingsStore,
    environ: Mapping[str, str],
    overrides: Mapping[str, str] | None = None,
) -> str | None:
    if overrides and key in overrides:
        return overrides[key]
    from_environment = environ.get(key)
    if from_environment:
        return from_environment
    return store.get(key)


def default_settings_db_path() -> Path:
    override = os.environ.get(SETTINGS_DB_ENV)
    if override:
        return Path(override)
    return (
        Path.home() / "Library" / "Application Support" / "SportsNeurd" / "settings.db"
    )


class SettingsStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection, connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS settings ("
                "key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL)"
            )

    def _connect(self) -> AbstractContextManager[sqlite3.Connection]:
        return closing(sqlite3.connect(self.path))

    def get(self, key: str) -> str | None:
        with self._connect() as connection, connection:
            row = connection.execute(
                "SELECT value FROM settings WHERE key = ?", (key,)
            ).fetchone()
        return None if row is None else row[0]

    def put(self, key: str, value: str) -> None:
        with self._connect() as connection, connection:
            connection.execute(
                "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                "updated_at = excluded.updated_at",
                (key, value, datetime.now(UTC).isoformat()),
            )


def resolve_setting(
    key: str,
    store: SettingsStore,
    environ: Mapping[str, str] = os.environ,
) -> str:
    from_environment = environ.get(key)
    if from_environment:
        return from_environment
    from_database = store.get(key)
    if from_database is not None:
        return from_database
    raise SettingMissingError(
        f"required setting {key} is not set: define the environment variable {key} "
        f"or set {key} on the ADMIN screen (database: {store.path})"
    )


def set_admin_setting(
    key: str,
    value: str,
    store: SettingsStore,
    environ: MutableMapping[str, str] = os.environ,
) -> None:
    store.put(key, value)
    environ[key] = value


RESTART_REQUIRED_FIELDS = frozenset(
    {
        "bind_host",
        "port_start",
        "port_end",
        "cors_allowed_origins",
        "resource_root",
        "max_request_body_bytes",
        "training_log_level",
        "access_log_level",
        "batch_workers",
        "batch_queue_capacity",
        "max_batch_iterations",
        "balldontlie_request_interval_seconds",
        "balldontlie_ncaabb_request_interval_seconds",
        "worker_lease_seconds",
        "worker_idle_minutes",
        "shutdown_deadline_seconds",
        "performance_threshold",
        "smooth_training_data",
        "smooth_evaluation_data",
        "tournament_distance_factor",
        "process_manager",
    }
)


class LiveSettings:
    """Reads every attribute from the current settings resolution."""

    def __init__(
        self, store: SettingsStore, environ: Mapping[str, str] = os.environ
    ) -> None:
        self._store = store
        self._environ = environ

    def __getattr__(self, name: str) -> object:
        if name.startswith("_") or name not in AppSettings.model_fields:
            raise AttributeError(name)
        return getattr(load_app_settings(self._store, self._environ), name)


def secret_source(
    key: str, store: SettingsStore, environ: Mapping[str, str] = os.environ
) -> Callable[[], str | None]:
    return lambda: _resolve_optional(key, store, environ)


def _display(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    return str(value)


def _source_of(key: str, store: SettingsStore, environ: Mapping[str, str]) -> str:
    if environ.get(key) and environ.get(key) != store.get(key):
        return "environment"
    return "database" if store.get(key) is not None else "environment"


def admin_setting_rows(
    store: SettingsStore, environ: Mapping[str, str] = os.environ
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for key, name in _app_setting_keys().items():
        raw = _resolve_optional(key, store, environ)
        if raw is not None:
            source, value = _source_of(key, store, environ), raw
        else:
            source, value = None, ""
        rows.append(
            {
                "key": key,
                "value": value,
                "source": source,
                "secret": False,
                "restartRequired": name in RESTART_REQUIRED_FIELDS,
            }
        )
    for key in SECRET_KEYS:
        raw = _resolve_optional(key, store, environ)
        if raw is None:
            source, value = None, ""
        else:
            source, value = _source_of(key, store, environ), raw
        rows.append(
            {
                "key": key,
                "value": value,
                "source": source,
                "secret": True,
                "restartRequired": False,
            }
        )
    return rows


def update_admin_setting(
    key: str,
    value: str,
    store: SettingsStore,
    environ: MutableMapping[str, str] = os.environ,
) -> None:
    if key in SECRET_KEYS:
        if not value.strip():
            raise SettingInvalidError(f"{key} must not be empty")
    elif key not in _app_setting_keys():
        raise SettingInvalidError(f"unknown setting {key}")
    try:
        load_app_settings(store, environ, overrides={key: value})
    except ValidationError as error:
        raise SettingInvalidError(f"invalid value for {key}: {error}") from error
    set_admin_setting(key, value, store, environ)
