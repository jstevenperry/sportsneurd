import logging

import pytest
from pydantic import ValidationError
from settings_helpers import make_settings, seeded_values

from sportsneurd.config import AppSettings
from sportsneurd.main import _configure_training_logging


def test_appsettings_has_no_code_defaults() -> None:
    with pytest.raises(ValidationError):
        AppSettings(_env_file=None)


def test_batch_iteration_limit_from_seeded_value_and_override() -> None:
    assert make_settings().max_batch_iterations == 10000
    assert make_settings(max_batch_iterations=300).max_batch_iterations == 300


def test_training_log_level_seeded_as_info() -> None:
    assert make_settings().training_log_level == "INFO"


def test_training_log_level_read_from_environment_when_field_not_passed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SPORTSNEURD_TRAINING_LOG_LEVEL", "debug")

    settings = AppSettings(
        _env_file=None, **seeded_values(exclude=["training_log_level"])
    )

    assert settings.training_log_level == "DEBUG"


def test_training_log_level_rejects_unsupported_values() -> None:
    with pytest.raises(ValidationError):
        make_settings(training_log_level="WARNING")


def test_access_log_level_rejects_unsupported_environment_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SPORTSNEURD_ACCESS_LOG_LEVEL", "invalid")

    with pytest.raises(ValidationError):
        AppSettings(_env_file=None, **seeded_values(exclude=["access_log_level"]))


def test_training_debug_and_batch_info_output_without_existing_logging_handlers(
    capsys: pytest.CaptureFixture[str],
) -> None:
    root_logger = logging.getLogger()
    training_logger = logging.getLogger("sportsneurd.application.training")
    batch_logger = logging.getLogger("sportsneurd.application.batch")
    previous_handlers = root_logger.handlers[:]
    previous_root_level = root_logger.level
    previous_training_level = training_logger.level
    previous_batch_level = batch_logger.level
    try:
        root_logger.handlers.clear()
        _configure_training_logging("INFO")
        training_logger.debug("Network training completed with metrics")
        batch_logger.info("Batch iteration started iteration=1/2 remaining_after=1")
        output = capsys.readouterr().err
        assert "Network training completed with metrics" not in output
        assert "Batch iteration started iteration=1/2 remaining_after=1" in output

        _configure_training_logging("DEBUG")
        training_logger.debug("Network training completed with metrics")
        output = capsys.readouterr().err
        assert "DEBUG:sportsneurd.application.training:" in output
        assert "Network training completed with metrics" in output
    finally:
        root_logger.handlers[:] = previous_handlers
        root_logger.setLevel(previous_root_level)
        training_logger.setLevel(previous_training_level)
        batch_logger.setLevel(previous_batch_level)
