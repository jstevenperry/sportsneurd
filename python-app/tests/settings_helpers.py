"""Builds AppSettings from the seeded defaults so tests stay independent of the DB."""

from collections.abc import Iterable

from sportsneurd.config import AppSettings
from sportsneurd.settings_store import (
    DEFAULT_SETTINGS,
    _app_setting_keys,
    _parse_field,
)


def seeded_values(exclude: Iterable[str] = ()) -> dict[str, object]:
    """Return the seeded default for each field, minus any excluded field names."""
    skipped = set(exclude)
    values: dict[str, object] = {}
    for key, raw in DEFAULT_SETTINGS.items():
        name = _app_setting_keys()[key]
        if name not in skipped:
            values[name] = _parse_field(name, raw)
    return values


def make_settings(**overrides: object) -> AppSettings:
    return AppSettings(_env_file=None, **{**seeded_values(), **overrides})
