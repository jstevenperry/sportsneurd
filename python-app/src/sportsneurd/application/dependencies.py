"""Typed application dependency bundle for the application factory."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol

from sportsneurd.application.daily_scheduler import DailyScheduler
from sportsneurd.application.data_download import DownloadService
from sportsneurd.application.job_history import JobHistory
from sportsneurd.application.odds_download import OddsDownloadService
from sportsneurd.application.training import (
    ModelRepository,
    TrainingRequest,
    TrainingService,
)
from sportsneurd.domain.models import ModelHandle
from sportsneurd.domain.schemas import SportSchema
from sportsneurd.settings_store import SettingsStore
from sportsneurd.sports.registry import SportRegistry
from sportsneurd.status import StatusService


class ApiModelRepository(ModelRepository, Protocol):
    def list_networks(self, sport: str) -> tuple[Mapping[str, object], ...]: ...

    def get_network(self, model_id: str, sport: str) -> Mapping[str, object] | None: ...

    def list_all_networks(self) -> tuple[Mapping[str, object], ...]: ...

    def load(self, model_id: str, sport: str, schema: SportSchema) -> ModelHandle: ...


class BatchRunner(Protocol):
    def submit(
        self,
        request: TrainingRequest,
        *,
        number_of_iterations: int,
        request_body: Mapping[str, object] | None = None,
    ) -> Mapping[str, object]: ...

    def cancel(self, run_id: str) -> bool: ...

    def shutdown(self, timeout_seconds: float = 30.0) -> bool: ...


class TournamentRunner(Protocol):
    def years(self, sport: str) -> tuple[int, ...]: ...

    def run(self, sport: str, request: Mapping[str, object]) -> str: ...

    def run_counted(
        self, sport: str, request: Mapping[str, object]
    ) -> tuple[str, int]: ...

    def cancel(self, run_id: str) -> bool: ...


class EvaluationRunner(Protocol):
    def evaluate(
        self, sport: str, model_id: str, evaluation_year: int
    ) -> Mapping[str, object]: ...


@dataclass(frozen=True, slots=True)
class ApplicationDependencies:
    registry: SportRegistry
    training: TrainingService
    models: ApiModelRepository
    batch: BatchRunner | None = None
    tournaments: TournamentRunner | None = None
    evaluation: EvaluationRunner | None = None
    available_training_years: Callable[[str], tuple[int, ...]] | None = None
    status: StatusService | None = None
    downloads: DownloadService | None = None
    odds: OddsDownloadService | None = None
    daily_scheduler: DailyScheduler | None = None
    job_history: JobHistory | None = None
    predictions: Callable[[str, int], Mapping[str, object]] | None = None
    settings_store: SettingsStore | None = None
