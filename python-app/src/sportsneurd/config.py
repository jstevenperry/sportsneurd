"""Validated deployment settings."""

from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SPORTSNEURD_", env_file=".env", extra="ignore"
    )

    # Every field is required: values come from the settings DB (seeded with
    # defaults at startup) or from a SPORTSNEURD_* environment variable.
    bind_host: str
    port_start: int = Field(ge=1, le=65535)
    port_end: int = Field(ge=1, le=65535)
    cors_allowed_origins: list[str]
    resource_root: Path
    odds_schedule_sports: list[str]
    download_schedule_sports: list[str]
    performance_threshold: float = Field(ge=0, le=100)
    max_request_body_bytes: int = Field(gt=0)
    shutdown_deadline_seconds: float = Field(gt=0)
    batch_workers: int = Field(ge=1)
    simulation_workers: int = Field(ge=1)
    batch_queue_capacity: int = Field(ge=0)
    max_batch_iterations: int = Field(ge=1)
    training_log_level: Literal["DEBUG", "INFO"]
    access_log_level: Literal["DEBUG", "INFO"]
    tournament_distance_factor: float
    smooth_training_data: bool
    smooth_evaluation_data: bool
    process_manager: bool
    worker_idle_minutes: float = Field(gt=0, allow_inf_nan=False)
    worker_lease_seconds: float = Field(gt=0, allow_inf_nan=False)
    balldontlie_request_interval_seconds: float = Field(gt=0, allow_inf_nan=False)
    balldontlie_ncaabb_request_interval_seconds: float = Field(
        gt=0, allow_inf_nan=False
    )

    @field_validator("training_log_level", "access_log_level", mode="before")
    @classmethod
    def normalize_log_level(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_port_range(self) -> "AppSettings":
        if self.port_end < self.port_start:
            raise ValueError("sportsneurd.port.end must not be less than start")
        return self

    @property
    def model_root(self) -> Path:
        return self.resource_root / "Networks"
