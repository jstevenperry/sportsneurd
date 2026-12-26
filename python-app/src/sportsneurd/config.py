"""Validated deployment settings."""

from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SPORTSNEURD_", env_file=".env", extra="ignore"
    )

    bind_host: str = "127.0.0.1"
    port_start: int = Field(default=8287, ge=1, le=65535)
    port_end: int = Field(default=8400, ge=1, le=65535)
    cors_allowed_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )
    resource_root: Path = Path("resources")
    odds_schedule_sports: list[str] = Field(default_factory=lambda: ["NBA", "NFL", "NCAABB"])
    download_schedule_sports: list[str] = Field(default_factory=lambda: ["NBA", "NFL"])
    performance_threshold: float = Field(default=70.0, ge=0, le=100)
    max_request_body_bytes: int = Field(default=1_048_576, gt=0)
    shutdown_deadline_seconds: float = Field(default=30.0, gt=0)
    batch_workers: int = Field(default=1, ge=1)
    simulation_workers: int = Field(default=4, ge=1)
    batch_queue_capacity: int = Field(default=10, ge=0)
    max_batch_iterations: int = Field(default=10000, ge=1)
    training_log_level: Literal["DEBUG", "INFO"] = "INFO"
    access_log_level: Literal["DEBUG", "INFO"] = "INFO"
    tournament_distance_factor: float = 0.0
    smooth_training_data: bool = False
    smooth_evaluation_data: bool = True
    process_manager: bool = False
    worker_idle_minutes: float = Field(default=5, gt=0, allow_inf_nan=False)
    worker_lease_seconds: float = Field(default=900, gt=0, allow_inf_nan=False)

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
