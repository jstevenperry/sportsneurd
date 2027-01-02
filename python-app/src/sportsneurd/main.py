"""FastAPI application factory and Uvicorn entry point."""

import asyncio
import contextlib
import functools
import logging
import os
import secrets
import signal
import socket
import tempfile
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

import psutil
import uvicorn
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from sportsneurd.adapters.balldontlie import RequestThrottle
from sportsneurd.adapters.filesystem_resources import FilesystemDatasetProvider
from sportsneurd.adapters.keras_backend import KerasBackend
from sportsneurd.adapters.model_repository import FilesystemModelRepository
from sportsneurd.api.admin import (
    create_admin_router,
    create_odds_router,
    create_snapshot_router,
)
from sportsneurd.api.cfb import create_sport_router as create_cfb_router
from sportsneurd.api.common import UnhandledErrorMiddleware, install_error_handlers
from sportsneurd.api.jobs_admin import create_jobs_router
from sportsneurd.api.mlb import create_sport_router as create_mlb_router
from sportsneurd.api.nba import create_sport_router as create_nba_router
from sportsneurd.api.ncaabb import create_sport_router as create_ncaabb_router
from sportsneurd.api.nfl import create_sport_router as create_nfl_router
from sportsneurd.api.settings_admin import create_settings_router
from sportsneurd.application.batch import BatchService
from sportsneurd.application.daily_scheduler import (
    LOCK_FILE_NAME,
    DailyJob,
    DailyScheduler,
    SchedulerLock,
    SlotJob,
)
from sportsneurd.application.data_download import DownloadService
from sportsneurd.application.dependencies import ApplicationDependencies
from sportsneurd.application.download_scheduler import (
    latest_season_year,
    season_download_jobs,
)
from sportsneurd.application.evaluation import EvaluationService
from sportsneurd.application.job_history import (
    JOB_HISTORY_FILE_NAME,
    JobHistory,
    record_job,
)
from sportsneurd.application.odds_download import CENTRAL_TIME, OddsDownloadService
from sportsneurd.application.odds_scheduler import (
    OddsDownloadRun,
    odds_run_times,
)
from sportsneurd.application.predictions import predictions_source
from sportsneurd.application.process_io import read_process_disk_io
from sportsneurd.application.process_manager import ProcessManager
from sportsneurd.application.simulation_workers import build_simulation_dependencies
from sportsneurd.application.snapshot_scheduler import SnapshotService, snapshot_job
from sportsneurd.application.tournament import TournamentService
from sportsneurd.application.training import TrainingService
from sportsneurd.application.worker_lifecycle import (
    InvalidWorkerLease,
    WorkerLifecycle,
    read_log,
)
from sportsneurd.config import AppSettings
from sportsneurd.domain.errors import ConflictError
from sportsneurd.ports import NoFreePortError, bind_first_free_port
from sportsneurd.settings_store import (
    LiveSettings,
    SettingInvalidError,
    SettingMissingError,
    SettingsStore,
    default_settings_db_path,
    load_app_settings,
    secret_source,
    seed_default_settings,
)
from sportsneurd.sports.cfb.module import CFB
from sportsneurd.sports.mlb.module import MLB
from sportsneurd.sports.nba.csv_repository import canonicalize_team
from sportsneurd.sports.nba.module import NBA
from sportsneurd.sports.ncaabb.module import NCAABB
from sportsneurd.sports.ncaabb.team_names import ncaabb_team_key
from sportsneurd.sports.nfl.module import NFL
from sportsneurd.sports.registry import SportRegistry
from sportsneurd.status import process_status

logger = logging.getLogger(__name__)


class LeaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    leaseId: str = Field(min_length=1)


class AcquireRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


_RUN_POST_PATHS = frozenset(
    f"/{sport}/{path}"
    for sport in ("ncaabb", "mlb", "nfl", "cfb", "nba")
    for path in ("networks", "networks/batch", "simulations")
) | {"/admin/downloads", "/admin/odds/downloads"}


class WorkerActivityMiddleware:
    def __init__(self, app: ASGIApp, *, lifecycle: WorkerLifecycle) -> None:
        self.app = app
        self.lifecycle = lifecycle

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        root_path = scope.get("root_path", "").rstrip("/")
        if root_path and path.startswith(root_path + "/"):
            path = path[len(root_path) :]
        if (
            path in ("/status", "/status/logs", "/status/metrics")
            or (path == "/status/shutdown" and scope["method"] == "POST")
            or path.startswith("/_worker/")
        ):
            await self.app(scope, receive, send)
            return
        require_lease = (
            scope["method"] == "POST" and path.rstrip("/") in _RUN_POST_PATHS
        )
        lease_headers = [
            value.decode("latin-1")
            for name, value in scope["headers"]
            if name.lower() == b"x-worker-lease"
        ]
        lease = lease_headers[0] if len(lease_headers) == 1 else None
        try:
            accepted = self.lifecycle.begin_request(
                require_lease=require_lease, lease=lease
            )
        except InvalidWorkerLease:
            correlation_id = next(
                (
                    value.decode("latin-1")
                    for name, value in scope["headers"]
                    if name.lower() == b"x-correlation-id"
                ),
                None,
            )
            await JSONResponse(
                status_code=409,
                content={
                    "code": "conflict",
                    "message": "a valid worker lease is required",
                    "details": [],
                    "correlationId": correlation_id,
                },
            )(scope, receive, send)
            return
        if not accepted:
            await JSONResponse(
                status_code=503, content={"detail": "worker is shutting down"}
            )(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        finally:
            self.lifecycle.end_request()


class RequestSizeLimitMiddleware:
    def __init__(self, app: ASGIApp, *, max_request_body_bytes: int) -> None:
        self.app = app
        self.max_request_body_bytes = max_request_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                continue
            body.extend(message.get("body", b""))
            if len(body) > self.max_request_body_bytes:
                correlation_id = next(
                    (
                        value.decode("latin-1")
                        for key, value in scope["headers"]
                        if key.lower() == b"x-correlation-id"
                    ),
                    None,
                )
                response = JSONResponse(
                    status_code=413,
                    content={
                        "code": "request_too_large",
                        "message": "request body exceeds configured limit",
                        "correlationId": correlation_id,
                    },
                )
                await response(scope, receive, send)
                return
            if not message.get("more_body", False):
                break

        replayed = False

        async def replay_receive() -> Message:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)


UI_APP_DIR = Path(__file__).resolve().parents[3] / "ui-app"


def balldontlie_interval_for(settings: AppSettings) -> Callable[[str], float]:
    def interval_for(sport: str) -> float:
        if sport == "NCAABB":
            return settings.balldontlie_ncaabb_request_interval_seconds
        return settings.balldontlie_request_interval_seconds

    return interval_for


def create_app(settings: AppSettings, dependencies: ApplicationDependencies) -> FastAPI:
    _configure_training_logging(settings.training_log_level)
    _configure_access_logging(settings.access_log_level)
    settings.model_root.mkdir(parents=True, exist_ok=True)
    worker_token = os.environ.get("SPORTSNEURD_WORKER_TOKEN")
    lifecycle = (
        WorkerLifecycle(
            dependencies.status or process_status(),
            settings.worker_idle_minutes * 60,
            startup="SPORTSNEURD_WORKER_SOCKET_FD" in os.environ,
            lease_seconds=settings.worker_lease_seconds,
            extra_activity=getattr(dependencies.batch, "activity", None),
        )
        if worker_token
        else None
    )
    manager = (
        ProcessManager(settings) if settings.process_manager and not lifecycle else None
    )

    async def monitor() -> None:
        while True:
            await asyncio.sleep(0.5)
            if manager:
                await asyncio.to_thread(manager.reap)
            if lifecycle and lifecycle.should_stop():
                os.kill(os.getpid(), signal.SIGINT)
                return

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        _verify_writable_directory(settings.model_root)
        if manager is not None:
            manager.start()
        scheduler_task = (
            asyncio.create_task(dependencies.daily_scheduler.run())
            if dependencies.daily_scheduler is not None and not lifecycle
            else None
        )
        monitor_task = asyncio.create_task(monitor()) if lifecycle or manager else None
        try:
            yield
        finally:
            if monitor_task is not None:
                monitor_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await monitor_task
            if manager is not None:
                await asyncio.to_thread(manager.close)
            if scheduler_task is not None:
                scheduler_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await scheduler_task
            if dependencies.batch is not None:
                stopped = await asyncio.to_thread(
                    dependencies.batch.shutdown,
                    settings.shutdown_deadline_seconds,
                )
                if not stopped:
                    logger.error(
                        "batch workers did not stop within %.3f seconds",
                        settings.shutdown_deadline_seconds,
                    )

    app = FastAPI(title="Sportsneurd Python", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        RequestSizeLimitMiddleware,
        max_request_body_bytes=settings.max_request_body_bytes,
    )
    if lifecycle:
        app.add_middleware(WorkerActivityMiddleware, lifecycle=lifecycle)
    app.add_middleware(UnhandledErrorMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-Worker-Lease"],
        expose_headers=["X-Networks-Used"],
    )
    install_error_handlers(app)
    app.include_router(create_ncaabb_router("NCAABB", dependencies, settings))
    app.include_router(create_mlb_router("mlb", dependencies, settings))
    app.include_router(create_nfl_router("nfl", dependencies, settings))
    app.include_router(create_cfb_router("cfb", dependencies, settings))
    app.include_router(create_nba_router("nba", dependencies, settings))
    if dependencies.downloads is not None:
        app.include_router(create_admin_router(dependencies.downloads))
    if dependencies.odds is not None:
        app.include_router(create_odds_router(dependencies.odds))
    if dependencies.settings_store is not None:
        app.include_router(create_settings_router(dependencies.settings_store))
    if (
        dependencies.daily_scheduler is not None
        and dependencies.job_history is not None
    ):
        app.include_router(
            create_jobs_router(
                dependencies.daily_scheduler.jobs, dependencies.job_history
            )
        )
    app.include_router(create_snapshot_router(SnapshotService(ui_app_dir=UI_APP_DIR)))

    @app.get("/status")
    def status() -> dict[str, object]:
        service = dependencies.status or process_status()
        result = service.snapshot().to_dict()
        if lifecycle:
            result["role"] = "worker"
            result["managerId"] = os.environ.get("SPORTSNEURD_MANAGER_ID")
        elif manager:
            result["role"] = "manager"
            result["managerId"] = manager.manager_id
        if lifecycle or manager:
            result["pid"] = os.getpid()
        return result

    if manager is not None or lifecycle is not None:

        @app.get("/status/metrics")
        def process_metrics() -> dict[str, int | float | None]:
            process = psutil.Process()
            cpu_count = os.cpu_count()
            if cpu_count is None:
                raise RuntimeError("Could not determine logical CPU count")
            with process.oneshot():
                try:
                    disk_io = read_process_disk_io(process)
                except (OSError, NotImplementedError, psutil.Error) as error:
                    logger.warning("Disk I/O counters unavailable: %s", error)
                    disk_io = None
                return {
                    "cpuSeconds": time.process_time(),
                    "sampledAt": time.monotonic(),
                    "cpuCount": cpu_count,
                    "memoryBytes": process.memory_info().rss,
                    "systemMemoryBytes": psutil.virtual_memory().total,
                    "threads": process.num_threads(),
                    "uptimeSeconds": time.time() - process.create_time(),
                    "diskReadBytes": disk_io[0] if disk_io is not None else None,
                    "diskWriteBytes": disk_io[1] if disk_io is not None else None,
                }

    if manager is not None:

        @app.post("/manager/workers/acquire")
        def acquire_worker(request: AcquireRequest | None = None) -> dict[str, object]:
            try:
                port, lease = manager.acquire()
                return {
                    "port": port,
                    "leaseId": lease,
                    "leaseSeconds": settings.worker_lease_seconds,
                }
            except Exception as error:
                logger.exception("worker acquisition failed")
                raise HTTPException(503, "worker acquisition failed") from error

        @app.post("/manager/workers/{port}/release")
        def release_worker(port: int, request: LeaseRequest) -> dict[str, str]:
            if not 1 <= port <= 65535:
                raise HTTPException(422, "invalid port")
            try:
                released = manager.lease_action(port, request.leaseId, "release")
            except RuntimeError as error:
                raise HTTPException(503, "worker release failed") from error
            if not released:
                raise HTTPException(409, "unknown worker or lease")
            return {"status": "released"}

        @app.post("/manager/workers/{port}/renew")
        def renew_worker(port: int, request: LeaseRequest) -> dict[str, str]:
            if not 1 <= port <= 65535:
                raise HTTPException(422, "invalid port")
            try:
                renewed = manager.lease_action(port, request.leaseId, "renew")
            except RuntimeError as error:
                raise HTTPException(503, "worker renewal failed") from error
            if not renewed:
                raise HTTPException(409, "unknown worker or lease")
            return {"status": "renewed"}

    if lifecycle is not None:
        log_fd = int(os.environ["SPORTSNEURD_WORKER_LOG_FD"])

        def authenticate(token: str | None) -> None:
            if token is None or not secrets.compare_digest(
                token.encode(), (worker_token or "").encode()
            ):
                raise HTTPException(403, "invalid worker token")

        @app.get("/status/logs")
        def worker_logs(offset: int = Query(default=0, ge=0)) -> dict[str, object]:
            try:
                text, next_offset = read_log(log_fd, offset)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            return {"text": text, "offset": next_offset}

        @app.post("/_worker/ready")
        def worker_ready(
            x_worker_token: str | None = Header(default=None),
        ) -> dict[str, str]:
            authenticate(x_worker_token)
            try:
                return {"leaseId": lifecycle.finish_startup()}
            except ValueError as error:
                raise HTTPException(409, str(error)) from error

        @app.post("/_worker/acquire")
        def worker_acquire(
            x_worker_token: str | None = Header(default=None),
        ) -> dict[str, str]:
            authenticate(x_worker_token)
            lease = lifecycle.acquire()
            if lease is None:
                raise HTTPException(409, "worker is busy")
            return {"leaseId": lease}

        @app.post("/_worker/release")
        def worker_release(
            request: LeaseRequest, x_worker_token: str | None = Header(default=None)
        ) -> dict[str, str]:
            authenticate(x_worker_token)
            if not lifecycle.release(request.leaseId):
                raise HTTPException(409, "unknown lease")
            return {"status": "released"}

        @app.post("/_worker/renew")
        def worker_renew(
            request: LeaseRequest, x_worker_token: str | None = Header(default=None)
        ) -> dict[str, str]:
            authenticate(x_worker_token)
            if not lifecycle.renew(request.leaseId):
                raise HTTPException(409, "unknown lease")
            return {"status": "renewed"}

        @app.post("/_worker/drain")
        def worker_drain(
            x_worker_token: str | None = Header(default=None),
        ) -> dict[str, str]:
            authenticate(x_worker_token)
            lifecycle.drain()
            return {"status": "draining"}

    @app.delete("/status/runs/{correlation_id}", status_code=204)
    def dismiss_run(correlation_id: str) -> None:
        service = dependencies.status or process_status()
        service.dismiss_run(correlation_id)

    @app.post("/status/runs/{correlation_id}/cancel", status_code=202)
    def cancel_run(correlation_id: str) -> dict[str, str]:
        batch_cancelled = dependencies.batch is not None and dependencies.batch.cancel(
            correlation_id
        )
        simulation_cancelled = dependencies.tournaments is not None and (
            dependencies.tournaments.cancel(correlation_id)
        )
        download_cancelled = dependencies.downloads is not None and (
            dependencies.downloads.cancel(correlation_id)
        )
        if not (batch_cancelled or simulation_cancelled or download_cancelled):
            raise ConflictError(
                "run is not an active batch training, simulation, or download run"
            )
        return {"status": "cancelling"}

    @app.post("/status/shutdown", status_code=202)
    def shutdown(background: BackgroundTasks) -> dict[str, str]:
        if lifecycle is not None:
            if not lifecycle.request_shutdown():
                raise ConflictError(
                    "cannot shut down while worker is reserved or active"
                )
        else:
            service = dependencies.status or process_status()
            if service.has_active_runs():
                raise ConflictError("cannot shut down while runs are active")
        # Send SIGINT after the response is sent, so Uvicorn stops as it does on Ctrl+C.
        background.add_task(os.kill, os.getpid(), signal.SIGINT)
        return {"status": "shutting down"}

    @app.get("/health/live")
    def liveness() -> dict[str, str]:
        return {"status": "UP"}

    @app.get("/health/ready")
    def readiness() -> JSONResponse:
        try:
            _verify_writable_directory(settings.model_root)
        except OSError as error:
            return JSONResponse(
                status_code=503,
                content={"status": "DOWN", "message": str(error)},
            )
        return JSONResponse(status_code=200, content={"status": "UP"})

    return app


def create_application() -> FastAPI:
    store = SettingsStore(default_settings_db_path())
    seed_default_settings(store)
    settings = load_app_settings(store, require_secrets=True)
    live = LiveSettings(store)
    registry = SportRegistry((NCAABB, MLB, NFL, CFB, NBA))
    backend = KerasBackend()
    status = process_status()
    models = FilesystemModelRepository(settings.model_root, backend)
    provider = FilesystemDatasetProvider(settings.resource_root, registry)
    training = TrainingService(
        registry=registry,
        data=provider,
        backend=backend,
        models=models,
        status=status,
    )
    batch = BatchService(
        training=training,
        max_workers=settings.batch_workers,
        queue_capacity=settings.batch_queue_capacity,
        max_iterations=settings.max_batch_iterations,
        status=status,
    )
    tournaments = TournamentService(
        registry=registry,
        data=provider,
        models=models,
        backend=backend,
        status=status,
        available_tournament_years=provider.available_tournament_years,
        distance_factor=settings.tournament_distance_factor,
        nfl_playoff_results=provider.load_nfl_playoff_results,
        max_workers=live.simulation_workers,
        worker_factory=functools.partial(
            build_simulation_dependencies, settings.model_root
        ),
    )
    evaluation = EvaluationService(
        registry=registry,
        data=provider,
        models=models,
        backend=backend,
    )
    odds = OddsDownloadService(
        resource_root=settings.resource_root,
        api_key=secret_source("SPORTSNEURD_THEODDSAPI_KEY", store),
        status=status,
    )
    downloads = DownloadService(
        resource_root=settings.resource_root,
        api_token=secret_source("BALLDONTLIE_API_TOKEN", store),
        throttle=RequestThrottle(settings.balldontlie_request_interval_seconds),
        status=status,
        request_interval_for=balldontlie_interval_for(settings),
    )
    daily_jobs: list[DailyJob | SlotJob] = [
        SlotJob(
            "odds",
            odds_run_times(),
            OddsDownloadRun(odds, lambda: live.odds_schedule_sports),
        ),
        *season_download_jobs(
            service=downloads,
            sports=lambda: live.download_schedule_sports,
            latest_season=lambda sport: latest_season_year(
                settings.resource_root, sport
            ),
        ),
        snapshot_job(ui_app_dir=UI_APP_DIR),
    ]
    job_history = JobHistory(settings.resource_root / JOB_HISTORY_FILE_NAME)
    job_clock = functools.partial(datetime.now, CENTRAL_TIME)
    daily_scheduler = (
        None
        if os.environ.get("SPORTSNEURD_WORKER_TOKEN")
        else DailyScheduler(
            jobs=[record_job(job, job_history, job_clock) for job in daily_jobs],
            lock=SchedulerLock(settings.resource_root / LOCK_FILE_NAME),
        )
    )
    dependencies = ApplicationDependencies(
        registry=registry,
        training=training,
        models=models,
        batch=batch,
        tournaments=tournaments,
        evaluation=evaluation,
        available_training_years=provider.available_training_years,
        status=status,
        downloads=downloads,
        predictions=predictions_source(
            provider.data_root,
            {"NBA": canonicalize_team},
            team_keys={"NCAABB": ncaabb_team_key},
        ),
        odds=odds,
        daily_scheduler=daily_scheduler,
        job_history=job_history,
        settings_store=store,
    )
    return create_app(settings, dependencies)


def _configure_training_logging(level: str) -> None:
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("sportsneurd.application.training").setLevel(level)
    logging.getLogger("sportsneurd.application.batch").setLevel(logging.INFO)


class _AccessLogFilter(logging.Filter):
    def __init__(self, level: str) -> None:
        super().__init__()
        self.level = logging.DEBUG if level == "DEBUG" else logging.INFO

    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno == logging.INFO:
            record.levelno = logging.DEBUG
            record.levelname = "DEBUG"
        return record.levelno >= self.level


def _configure_access_logging(level: str) -> None:
    access_logger = logging.getLogger("uvicorn.access")
    # Uvicorn checks isEnabledFor(INFO) before creating its access records.
    access_logger.setLevel(logging.INFO)
    for existing in access_logger.filters[:]:
        if isinstance(existing, _AccessLogFilter):
            access_logger.removeFilter(existing)
    access_logger.addFilter(_AccessLogFilter(level))


def run() -> None:
    # basicConfig normally runs later, in create_application; configure it first
    # so startup failures reach the log.
    logging.basicConfig(level=logging.INFO)
    store = SettingsStore(default_settings_db_path())
    seed_default_settings(store)
    try:
        settings = load_app_settings(store, require_secrets=True)
    except (SettingMissingError, SettingInvalidError) as error:
        logger.error("startup failed: %s", error)
        raise SystemExit(1) from error
    inherited_socket = os.environ.get("SPORTSNEURD_WORKER_SOCKET_FD")
    if inherited_socket is not None:
        sock = socket.socket(fileno=int(inherited_socket))
    else:
        try:
            sock = bind_first_free_port(
                settings.bind_host, settings.port_start, settings.port_end
            )
        except NoFreePortError as error:
            logger.error("startup failed: %s", error)
            raise SystemExit(1) from error
    bound_port = sock.getsockname()[1]
    process_status().bind_port(bound_port)
    logger.info("sportsneurd listening on %s:%d", settings.bind_host, bound_port)
    config = uvicorn.Config(
        "sportsneurd.main:create_application",
        factory=True,
        workers=1,
    )
    uvicorn.Server(config).run(sockets=[sock])


def _verify_writable_directory(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path, prefix=".sportsneurd-ready-", delete=True
    ):
        pass


if __name__ == "__main__":
    run()
