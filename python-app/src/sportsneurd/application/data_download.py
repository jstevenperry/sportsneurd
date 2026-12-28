"""Background job that downloads season game data from the balldontlie API."""

import json
import logging
import re
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Any

import httpx

from sportsneurd.adapters.balldontlie import (
    BALLDONTLIE_BASE_URL,
    BalldontlieClient,
    RequestThrottle,
    request_interval_for_sport,
)
from sportsneurd.domain.errors import (
    ConflictError,
    NotFoundError,
    SportsneurdError,
    ValidationError,
)
from sportsneurd.status import Outcome, Progress, RunType, StatusService

logger = logging.getLogger(__name__)

LISTED_STATUS_CODES = frozenset({400, 401, 404, 406, 429, 500, 503})
MAX_RETRIES = 2
RATE_LIMIT_MAX_ATTEMPTS = 5
RATE_LIMIT_BACKOFF_SECONDS = 0.5
RATE_LIMITED_REQUEST_INTERVAL_SECONDS = 1.25
TRANSPORT_BACKOFF_SECONDS = 2.0
NO_DATA_FILE = "NO_DATA"
NO_DATA_LOG_FILE = "NO_DATA.log"
NO_DATA_LOG_MESSAGE = "All responses were empty, applying NO_DATA tag"
JOB_LOG_TAIL_LINES = 100
ALL_SEASONS_TOKEN = "ALL"
ALL_SEASONS_FIRST_YEAR = 2000
MIN_SEASON_YEAR = 1900
MAX_SEASON_YEAR = 2100
_SPORT_PATTERN = re.compile(r"^[A-Za-z]+$")
_ABBREVIATION_PATTERN = re.compile(r"^[A-Za-z0-9]+$")
_NCAABB_ABBREVIATION_PATTERN = re.compile(r"^[A-Za-z0-9&-]+$")


@dataclass(frozen=True)
class _SportRules:
    team_string_fields: tuple[str, ...]
    game_fields: tuple[tuple[str, type], ...]
    side_keys: tuple[str, str]
    period_names: tuple[str, ...]
    page_size: int | None = None
    score_fields: tuple[str, str] = ("home_team_score", "visitor_team_score")
    period_fields: tuple[str, ...] = ()
    requires_postseason: bool = True
    team_filter: Callable[[dict[str, Any]], bool] | None = None
    # Opponent abbreviations may be null even when the sport requires one.
    nullable_opponent_abbreviation: bool = False
    abbreviation_pattern: re.Pattern[str] = _ABBREVIATION_PATTERN


def _is_ncaabb_download_team(item: dict[str, Any]) -> bool:
    """Keep only teams with a conference and a usable abbreviation."""
    abbreviation = item.get("abbreviation")
    return (
        item.get("conference_id") is not None
        and isinstance(abbreviation, str)
        and _NCAABB_ABBREVIATION_PATTERN.fullmatch(abbreviation) is not None
    )


_NFL_RULES = _SportRules(
    team_string_fields=("conference", "division", "location", "name", "full_name"),
    game_fields=(("venue", str), ("summary", str), ("week", int)),
    side_keys=("home_team", "visitor_team"),
    period_names=("q1", "q2", "q3", "q4", "ot"),
)
_NBA_RULES = _SportRules(
    team_string_fields=("conference", "division", "city", "name", "full_name"),
    game_fields=(),
    side_keys=("home", "visitor"),
    period_names=("q1", "q2", "q3", "q4", "ot1", "ot2", "ot3"),
    page_size=100,
)
_NCAABB_RULES = _SportRules(
    team_string_fields=("name", "full_name"),
    game_fields=(),
    side_keys=("home_team", "visitor_team"),
    period_names=(),
    page_size=100,
    score_fields=("home_score", "away_score"),
    nullable_opponent_abbreviation=True,
    period_fields=(
        "home_score_h1",
        "away_score_h1",
        "home_score_h2",
        "away_score_h2",
        "home_score_ot",
        "away_score_ot",
    ),
    requires_postseason=False,
    team_filter=_is_ncaabb_download_team,
    abbreviation_pattern=_NCAABB_ABBREVIATION_PATTERN,
)


def _rules_for(sport: str) -> _SportRules:
    upper = sport.upper()
    if upper == "NBA":
        return _NBA_RULES
    if upper == "NCAABB":
        return _NCAABB_RULES
    return _NFL_RULES


def _api_sport(sport: str) -> str:
    """Return the balldontlie path segment for a sport (NCAABB is served as ncaab)."""
    return "ncaab" if sport.upper() == "NCAABB" else sport.lower()


class MissingApiTokenError(SportsneurdError):
    code = "missing_api_token"


class ActiveDownloadJobError(ConflictError):
    def __init__(self, active_job_id: str) -> None:
        super().__init__("a balldontlie download job is already running")
        self.active_job_id = active_job_id


class JobState(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    COMPLETED_WITH_ERRORS = "completed_with_errors"
    FAILED = "failed"
    CANCELLED = "cancelled"


def format_elapsed(seconds: float) -> str:
    """Render a duration as HH:MM:SS, rounding to the nearest second."""
    total = round(seconds)
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def _outcome_for(state: "JobState") -> Outcome:
    if state is JobState.CANCELLED:
        return Outcome.CANCELLED
    if state is JobState.FAILED:
        return Outcome.FAILED
    return Outcome.COMPLETED


def _result_message(job: "DownloadJob", outcome: Outcome) -> str:
    if outcome is Outcome.CANCELLED:
        return f"Cancelled. {job.files_written} files written."
    if outcome is Outcome.FAILED:
        return f"Stopped. {job.last_error or 'unknown error'}"
    return (
        f"Finished. {job.files_written} files written, "
        f"{job.failed_requests} failed requests."
    )


def parse_seasons(raw: str, today: date) -> list[int]:
    """Parse a comma-separated list of years, or the special value ALL.

    ALL expands to every year from ALL_SEASONS_FIRST_YEAR through ``today.year``.
    """
    if raw == ALL_SEASONS_TOKEN:
        return list(range(ALL_SEASONS_FIRST_YEAR, today.year + 1))
    seasons: list[int] = []
    for part in raw.split(","):
        if not part.isdigit():
            raise ValidationError(
                f"season must be comma-separated years or {ALL_SEASONS_TOKEN}: {raw!r}"
            )
        year = int(part)
        if not MIN_SEASON_YEAR <= year <= MAX_SEASON_YEAR:
            raise ValidationError(f"season year out of range: {year}")
        if year in seasons:
            raise ValidationError(f"duplicate season: {year}")
        seasons.append(year)
    return seasons


class _JobLogTailHandler(logging.Handler):
    """Keeps the most recent formatted log lines for one download job."""

    def __init__(self, tail: deque[str]) -> None:
        super().__init__(level=logging.INFO)
        self._tail = tail
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        self._tail.append(self.format(record))


@dataclass
class DownloadJob:
    job_id: str
    sport: str
    seasons: list[int]
    state: JobState = JobState.RUNNING
    files_written: int = 0
    failed_requests: int = 0
    failed_teams: list[dict[str, object]] = field(default_factory=list)
    last_error: str | None = None
    elapsed_seconds: float = 0.0
    started_at: float = 0.0
    finished_at: float | None = None
    progress_current: int = 0
    progress_total: int = 0
    _cancel: threading.Event = field(default_factory=threading.Event, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _log_tail: deque[str] = field(
        default_factory=lambda: deque(maxlen=JOB_LOG_TAIL_LINES), repr=False
    )

    def to_dict(self) -> dict[str, object]:
        with self._lock:
            return {
                "jobId": self.job_id,
                "state": self.state.value,
                "sport": self.sport,
                "seasons": list(self.seasons),
                "filesWritten": self.files_written,
                "failedRequests": self.failed_requests,
                "failedTeams": [dict(entry) for entry in self.failed_teams],
                "lastError": self.last_error,
                "elapsedSeconds": self.elapsed_seconds,
                "progress": {
                    "current": self.progress_current,
                    "total": self.progress_total,
                },
            }


class _StopRun(Exception):
    """A response requires the entire job to stop."""


class _Cancelled(Exception):
    """The job was cancelled before its next request."""


class _ValidationFailure(Exception):
    def __init__(self, team: str | None, check: str, reason: str) -> None:
        self.team = team
        self.check = check
        self.reason = reason
        prefix = f"team={team} " if team else ""
        super().__init__(f"{prefix}check={check} reason={reason}")


class DownloadService:
    def __init__(
        self,
        *,
        resource_root: Path,
        api_token: str | None | Callable[[], str | None],
        throttle: RequestThrottle,
        base_url: str = BALLDONTLIE_BASE_URL,
        transport: httpx.BaseTransport | None = None,
        today: Callable[[], date] = date.today,
        clock: Callable[[], float] = time.monotonic,
        status: StatusService | None = None,
        request_interval_for: Callable[[str], float] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._resource_root = resource_root
        self._api_token_source = api_token if callable(api_token) else (lambda: api_token)
        self._throttle = throttle
        self._sleep = sleep
        self._request_interval_for = request_interval_for or (
            lambda sport: request_interval_for_sport(sport, {})
        )
        self._transport = transport
        self._base_url = base_url
        self._today = today
        self._clock = clock
        self._status = status if status is not None else StatusService()
        self._lock = threading.Lock()
        self._active_job_id: str | None = None
        self._jobs: dict[str, DownloadJob] = {}

    def parse_seasons(self, raw: str) -> list[int]:
        return parse_seasons(raw, self._today())

    def start(self, sport: str, season: int) -> DownloadJob:
        return self.start_seasons(sport, [season])

    def start_seasons(
        self,
        sport: str,
        seasons: Sequence[int],
    ) -> DownloadJob:
        if not _SPORT_PATTERN.fullmatch(sport):
            raise SportsneurdError(f"invalid sport: {sport!r}")
        if not self._api_token_source():
            raise MissingApiTokenError("BALLDONTLIE_API_TOKEN is not set")
        with self._lock:
            if self._active_job_id is not None:
                raise ActiveDownloadJobError(self._active_job_id)
            job = DownloadJob(
                job_id=str(uuid.uuid4()),
                sport=sport,
                seasons=list(seasons),
            )
            self._jobs[job.job_id] = job
            self._active_job_id = job.job_id
            self._status.start_run(
                RunType.DOWNLOAD,
                sport,
                job.job_id,
                request_body={"seasons": list(seasons)},
            )
        thread = threading.Thread(
            target=self._run,
            args=(job,),
            name=f"balldontlie-download-{job.job_id}",
            daemon=True,
        )
        thread.start()
        return job

    def get(self, job_id: str) -> DownloadJob:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise NotFoundError(f"download job {job_id} was not found")
        return job

    def cancel(self, job_id: str) -> bool:
        """Request cancellation of the active job. Returns False if it is not active."""
        with self._lock:
            if self._active_job_id != job_id:
                return False
            job = self._jobs[job_id]
        job._cancel.set()
        return True

    def _run(self, job: DownloadJob) -> None:
        job.started_at = self._clock()
        log_handler = _JobLogTailHandler(job._log_tail)
        logger.addHandler(log_handler)
        logger.info(
            "download job %s started sport=%s seasons=%s",
            job.job_id,
            job.sport,
            ",".join(str(season) for season in job.seasons),
        )
        client = BalldontlieClient(
            api_token=self._api_token_source() or "",
            throttle=self._throttle,
            base_url=self._base_url,
            transport=self._transport,
            interval_seconds=self._request_interval_for(job.sport),
        )
        try:
            self._download(job, client)
            with job._lock:
                job.state = (
                    JobState.SUCCEEDED
                    if job.failed_requests == 0
                    else JobState.COMPLETED_WITH_ERRORS
                )
        except _Cancelled:
            with job._lock:
                job.state = JobState.CANCELLED
            logger.warning("download job %s cancelled", job.job_id)
        except (_StopRun, _ValidationFailure) as error:
            with job._lock:
                job.last_error = str(error)
                job.state = JobState.FAILED
            logger.error("download job %s stopped: %s", job.job_id, error)
        except Exception as error:
            with job._lock:
                job.last_error = f"unexpected error: {type(error).__name__}"
                job.state = JobState.FAILED
            logger.exception("download job %s failed unexpectedly", job.job_id)
        finally:
            client.close()
            logger.removeHandler(log_handler)
            with job._lock:
                job.finished_at = self._clock()
                job.elapsed_seconds = job.finished_at - job.started_at
            outcome = _outcome_for(job.state)
            try:
                self._status.set_result(job.job_id, _result_message(job, outcome))
                self._status.end_run(job.job_id, outcome)
            except KeyError:
                logger.warning(
                    "download job %s is not registered in status", job.job_id
                )
            with self._lock:
                self._active_job_id = None
            logger.info(
                "download job %s finished state=%s files_written=%d failed_requests=%d "
                "elapsed=%s failed_teams=%s",
                job.job_id,
                job.state.value,
                job.files_written,
                job.failed_requests,
                format_elapsed(job.elapsed_seconds),
                ",".join(
                    f"{entry['season']}:{entry['abbreviation']}"
                    for entry in job.failed_teams
                )
                or "none",
            )

    def _download(self, job: DownloadJob, client: BalldontlieClient) -> None:
        api_sport = _api_sport(job.sport)
        sport_data_dir = self._resource_root / job.sport.upper() / "data"
        sport_data_dir.mkdir(parents=True, exist_ok=True)

        teams_response = self._request(
            job, client, f"/{api_sport}/v1/teams", (), "context=teams"
        )
        if teams_response is None:
            raise _StopRun(f"teams request failed after retries: {job.last_error}")
        rules = _rules_for(job.sport)
        teams_body = _parse_json(teams_response, None)
        teams_body, teams_content = _apply_team_filter(
            teams_body, teams_response.content, rules
        )
        teams = _validate_teams(teams_body, rules)
        with job._lock:
            job.progress_total = len(teams) * len(job.seasons)
        logger.info(
            "validation passed check=teams teams=%d team_list=%s",
            len(teams),
            [[team_id, abbreviation] for team_id, abbreviation in teams],
        )

        teams_path = sport_data_dir / "teams.json"
        _write_atomic(teams_path, teams_content)
        with job._lock:
            job.files_written += 1
        logger.info("wrote file %s", teams_path)

        for season in job.seasons:
            self._download_season(job, client, season, teams)

    def _download_season(
        self,
        job: DownloadJob,
        client: BalldontlieClient,
        season: int,
        teams: list[tuple[int, str]],
    ) -> None:
        rules = _rules_for(job.sport)
        season_dir = self._resource_root / job.sport.upper() / "data" / str(season)
        season_dir.mkdir(parents=True, exist_ok=True)

        if (season_dir / NO_DATA_FILE).exists():
            logger.info("skipping season=%d NO_DATA marker present", season)
            with job._lock:
                job.progress_current += len(teams)
            self._status.set_activity(
                job.job_id,
                f"Season {season}: skipped (NO_DATA)",
                Progress(current=job.progress_current, total=job.progress_total),
            )
            return

        season_has_data = False
        season_failed = False
        for team_id, abbreviation in teams:
            if job._cancel.is_set():
                raise _Cancelled()
            with job._lock:
                job.progress_current += 1
            self._status.set_activity(
                job.job_id,
                f"Season {season}: fetching games for {abbreviation}",
                Progress(current=job.progress_current, total=job.progress_total),
            )
            fetched = self._fetch_game_pages(
                job, client, season, team_id, abbreviation, rules
            )
            if fetched is None:
                season_failed = True
                with job._lock:
                    job.failed_teams.append(
                        {
                            "season": season,
                            "teamId": team_id,
                            "abbreviation": abbreviation,
                            "error": job.last_error,
                        }
                    )
                continue
            payload, raw_content = _check_games(fetched, season, abbreviation, rules)
            if not payload["data"]:
                logger.info(
                    "no games returned season=%d team_id=%d abbreviation=%s",
                    season,
                    team_id,
                    abbreviation,
                )
                continue
            season_has_data = True
            path = season_dir / f"games_{abbreviation}.json"
            if path.exists():
                archive_dir = season_dir / "archive"
                archive_dir.mkdir(parents=True, exist_ok=True)
                archived = (
                    archive_dir / f"games_{abbreviation}.json.{self._today():%Y%m%d}"
                )
                path.replace(archived)
                logger.info("renamed existing file to %s", archived)
            content = (
                raw_content if raw_content is not None else json.dumps(payload).encode()
            )
            _write_atomic(path, content)
            with job._lock:
                job.files_written += 1
            logger.info(
                "games downloaded season=%d team_id=%d abbreviation=%s games=%d",
                season,
                team_id,
                abbreviation,
                len(payload["data"]),
            )

        if not season_has_data and not season_failed:
            _write_atomic(
                season_dir / NO_DATA_FILE,
                f"No game data returned by provider for season {season}.\n".encode(),
            )
            log_text = NO_DATA_LOG_MESSAGE + "\n" + "\n".join(job._log_tail) + "\n"
            _write_atomic(season_dir / NO_DATA_LOG_FILE, log_text.encode())
            logger.info(
                "no games for any team; wrote %s season=%d", NO_DATA_FILE, season
            )

    def _fetch_game_pages(
        self,
        job: DownloadJob,
        client: BalldontlieClient,
        season: int,
        team_id: int,
        abbreviation: str,
        rules: _SportRules,
    ) -> tuple[dict[str, Any], bytes | None] | None:
        """Return the combined games body and, for a single page, its raw bytes.

        Follows meta.next_cursor until it is null. Returns None when a request fails.
        """
        api_sport = _api_sport(job.sport)
        data: list[Any] = []
        seen_cursors: set[int] = set()
        cursor: int | None = None
        while True:
            params = (
                ("seasons[]", str(season)),
                ("team_ids[]", str(team_id)),
            )
            if rules.page_size is not None:
                params += (("per_page", str(rules.page_size)),)
            if cursor is not None:
                params += (("cursor", str(cursor)),)
            response = self._request(
                job,
                client,
                f"/{api_sport}/v1/games",
                params,
                f"season={season} team_id={team_id} abbreviation={abbreviation}",
            )
            if response is None:
                return None
            body = _parse_json(response, abbreviation)
            page_data = body.get("data")
            if not isinstance(page_data, list):
                raise _ValidationFailure(
                    abbreviation, "data_array", "data must be an array"
                )
            meta = body.get("meta")
            if not isinstance(meta, dict):
                raise _ValidationFailure(
                    abbreviation, "meta_object", "meta must be an object"
                )
            data.extend(page_data)
            next_cursor = meta.get("next_cursor")
            if next_cursor is None:
                if cursor is None:
                    return body, response.content
                return {"data": data, "meta": {**meta, "next_cursor": None}}, None
            if not isinstance(next_cursor, int) or next_cursor in seen_cursors:
                raise _ValidationFailure(
                    abbreviation,
                    "meta_next_cursor",
                    f"cursor {next_cursor} repeats; pagination cannot advance",
                )
            seen_cursors.add(next_cursor)
            cursor = next_cursor
            logger.info(
                "fetching page season=%d abbreviation=%s cursor=%d",
                season,
                abbreviation,
                cursor,
            )

    def _request(
        self,
        job: DownloadJob,
        client: BalldontlieClient,
        path: str,
        params: tuple[tuple[str, str], ...],
        context: str,
    ) -> httpx.Response | None:
        attempts = MAX_RETRIES + 1
        query = " ".join(f"{key}={value}" for key, value in params)
        scope = f"{context} path={path} query={query}".rstrip()
        failure = ""
        failures = 0
        rate_limit_hits = 0
        while failures < attempts:
            if job._cancel.is_set():
                raise _Cancelled()
            try:
                response = client.get(path, params)
            except httpx.TransportError as error:
                failures += 1
                failure = f"{type(error).__name__}: {error} {scope}"
                logger.warning(
                    "request failed attempt=%d/%d %s error=%s",
                    failures,
                    attempts,
                    scope,
                    failure,
                )
                if failures < attempts:
                    self._sleep(TRANSPORT_BACKOFF_SECONDS * 2 ** (failures - 1))
                continue
            url = str(response.request.url)
            logger.info(
                "request %s status=%d rate_limit_hits=%d",
                path,
                response.status_code,
                rate_limit_hits,
            )
            if 200 <= response.status_code < 300:
                return response
            message = _provider_message(response)
            if response.status_code == 429:
                rate_limit_hits += 1
                failure = f"HTTP 429 {scope} url={url} message={message}"
                if rate_limit_hits >= RATE_LIMIT_MAX_ATTEMPTS:
                    with job._lock:
                        job.failed_requests += 1
                    raise _StopRun(failure)
                delay = _retry_after_seconds(response) or (
                    RATE_LIMIT_BACKOFF_SECONDS * 2 ** (rate_limit_hits - 1)
                )
                logger.warning(
                    "rate limited; waiting %.1fs before retry %s",
                    delay,
                    scope,
                )
                self._sleep(delay)
                client.slow_down(RATE_LIMITED_REQUEST_INTERVAL_SECONDS)
                continue
            if response.status_code in LISTED_STATUS_CODES:
                with job._lock:
                    job.failed_requests += 1
                raise _StopRun(
                    f"HTTP {response.status_code} {scope} url={url} message={message}"
                )
            failures += 1
            failure = f"HTTP {response.status_code} {scope} url={url} message={message}"
        with job._lock:
            job.failed_requests += 1
            job.last_error = failure
        logger.error(
            "request failed after %d attempts: %s",
            attempts,
            failure,
        )
        return None


def _retry_after_seconds(response: httpx.Response) -> float | None:
    raw = response.headers.get("Retry-After")
    if raw is None:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _provider_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text[:200]
    if isinstance(body, dict):
        for key in ("message", "error"):
            if isinstance(body.get(key), str):
                return str(body[key])[:200]
    return response.text[:200]


def _parse_json(response: httpx.Response, team: str | None) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError as error:
        raise _ValidationFailure(
            team, "json", f"body is not valid JSON: {error}"
        ) from error
    if not isinstance(body, dict):
        raise _ValidationFailure(team, "json_object", "body is not a JSON object")
    return body


def _require(
    record: dict[str, Any],
    field_name: str,
    expected: type,
    *,
    team: str | None,
    nullable: bool = False,
) -> Any:
    if field_name not in record:
        raise _ValidationFailure(team, f"field:{field_name}", "field is missing")
    value = record[field_name]
    if value is None and nullable:
        return None
    is_bool = isinstance(value, bool)
    matches = isinstance(value, expected) and not (expected is int and is_bool)
    if not matches:
        raise _ValidationFailure(
            team,
            f"field:{field_name}",
            f"expected {expected.__name__}, found {type(value).__name__}",
        )
    return value


def _validate_team_object(
    team_obj: dict[str, Any],
    team: str | None,
    rules: _SportRules,
    *,
    nullable_abbreviation: bool = False,
) -> None:
    _require(team_obj, "id", int, team=team)
    _require(team_obj, "abbreviation", str, team=team, nullable=nullable_abbreviation)
    for name in rules.team_string_fields:
        _require(team_obj, name, str, team=team)


def _validate_teams(body: dict[str, Any], rules: _SportRules) -> list[tuple[int, str]]:
    data = body.get("data")
    if not isinstance(data, list) or not data:
        raise _ValidationFailure(None, "data_array", "data must be a non-empty array")
    seen_ids: set[int] = set()
    teams: list[tuple[int, str]] = []
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise _ValidationFailure(
                None, "team_object", f"item {index} is not an object"
            )
        _validate_team_object(item, None, rules)
        team_id = int(item["id"])
        abbreviation = str(item["abbreviation"])
        if not rules.abbreviation_pattern.fullmatch(abbreviation):
            raise _ValidationFailure(
                abbreviation, "abbreviation", "must contain only letters and digits"
            )
        if team_id in seen_ids:
            raise _ValidationFailure(
                abbreviation, "unique_id", f"duplicate id {team_id}"
            )
        seen_ids.add(team_id)
        teams.append((team_id, abbreviation))
    return teams


def _apply_team_filter(
    body: dict[str, Any], content: bytes, rules: _SportRules
) -> tuple[dict[str, Any], bytes]:
    """Drop teams the sport's rules exclude; return the body and bytes to store."""
    data = body.get("data")
    if rules.team_filter is None or not isinstance(data, list):
        return body, content
    kept = [
        item for item in data if not isinstance(item, dict) or rules.team_filter(item)
    ]
    filtered = {"data": kept}
    return filtered, json.dumps(filtered).encode()


def _check_games(
    fetched: tuple[dict[str, Any], bytes | None],
    season: int,
    abbreviation: str,
    rules: _SportRules,
) -> tuple[dict[str, Any], bytes | None]:
    """Validate fetched games and keep their raw bytes."""
    payload, raw_content = fetched
    _validate_games(payload, abbreviation, season, rules)
    logger.info("validation passed check=games team=%s", abbreviation)
    return payload, raw_content


def _validate_games(
    body: dict[str, Any],
    team: str,
    season: int,
    rules: _SportRules,
) -> None:
    data = body.get("data")
    if not isinstance(data, list):
        raise _ValidationFailure(team, "data_array", "data must be an array")
    meta = body.get("meta")
    if not isinstance(meta, dict):
        raise _ValidationFailure(team, "meta_object", "meta must be an object")
    for index, game in enumerate(data):
        if not isinstance(game, dict):
            raise _ValidationFailure(
                team, "game_object", f"game {index} is not an object"
            )
        _require(game, "id", int, team=team)
        _require(game, "date", str, team=team)
        _require(game, "status", str, team=team)
        for field_name, expected in rules.game_fields:
            _require(game, field_name, expected, team=team, nullable=True)
        for score in rules.score_fields:
            _require(game, score, int, team=team, nullable=True)
        period_fields = rules.period_fields or tuple(
            f"{side}_{quarter}"
            for side in rules.side_keys
            for quarter in rules.period_names
        )
        for field_name in period_fields:
            _require(game, field_name, int, team=team, nullable=True)
        season_value = _require(game, "season", int, team=team)
        if season_value != season:
            raise _ValidationFailure(
                team, "season", f"expected {season}, found {season_value}"
            )
        if rules.requires_postseason:
            _require(game, "postseason", bool, team=team)
        home_team = game.get("home_team")
        visitor_team = game.get("visitor_team")
        if not isinstance(home_team, dict):
            raise _ValidationFailure(team, "home_team", "must be an object")
        if not isinstance(visitor_team, dict):
            raise _ValidationFailure(team, "visitor_team", "must be an object")
        _validate_team_object(
            home_team,
            team,
            rules,
            nullable_abbreviation=rules.nullable_opponent_abbreviation,
        )
        _validate_team_object(
            visitor_team,
            team,
            rules,
            nullable_abbreviation=rules.nullable_opponent_abbreviation,
        )
        participants = {
            home_team["abbreviation"],
            visitor_team["abbreviation"],
        }
        if team not in participants:
            raise _ValidationFailure(
                team,
                "team_participant",
                "requested team is not home_team or visitor_team",
            )


def _write_atomic(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_bytes(content)
    temporary.replace(path)
