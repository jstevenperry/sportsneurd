"""Download today's betting odds from The Odds API into the resource root."""

import json
import logging
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from sportsneurd.domain.errors import SportsneurdError, ValidationError
from sportsneurd.status import Outcome, RunType, StatusService

ODDS_API_BASE_URL = "https://api.the-odds-api.com"
ODDS_SPORTS_FILE_NAME = "TheOddsAPI_Sports.json"
ODDS_REQUEST_TIMEOUT_SECONDS = 30.0
ODDS_REQUEST_PARAMS = {
    "regions": "us",
    "markets": "h2h,spreads",
    "bookmakers": "draftkings",
    "oddsFormat": "american",
    "dateFormat": "iso",
    "includeLinks": "true",
    "includeSids": "true",
}
NO_ODDS_AVAILABLE = "NO ODDS AVAILABLE"
CENTRAL_TIME = ZoneInfo("America/Chicago")

# httpx logs full request URLs at INFO, and the API key is sent in the query string.
logging.getLogger("httpx").setLevel(logging.WARNING)

_SPORT_PATTERN = re.compile(r"^[A-Za-z]+$")

# SportsNeurd sport code -> The Odds API sport key. Absent sports are not fetched.
ODDS_SPORT_KEYS: dict[str, str] = {
    "CFB": "americanfootball_ncaaf",
    "NBA": "basketball_nba",
    "NCAABB": "basketball_ncaab",
    "NFL": "americanfootball_nfl",
}


class MissingOddsApiKeyError(SportsneurdError):
    code = "missing_odds_api_key"


class OddsApiError(Exception):
    """The Odds API call or response could not be used."""


@dataclass(frozen=True)
class OddsDownloadResult:
    job_id: str
    sport: str
    outcome: Outcome
    message: str

    def to_dict(self) -> dict[str, object]:
        return {
            "jobId": self.job_id,
            "sport": self.sport,
            "outcome": self.outcome.value,
            "message": self.message,
        }


def _local_today() -> date:
    return datetime.now(CENTRAL_TIME).date()


class OddsDownloadService:
    def __init__(
        self,
        *,
        resource_root: Path,
        api_key: str | None | Callable[[], str | None],
        transport: httpx.BaseTransport | None = None,
        today: Callable[[], date] = _local_today,
        status: StatusService | None = None,
    ) -> None:
        self._resource_root = resource_root
        self._api_key_source = api_key if callable(api_key) else (lambda: api_key)
        self._transport = transport
        self._today = today
        self._status = status if status is not None else StatusService()

    def download(self, sport: str) -> OddsDownloadResult:
        if not _SPORT_PATTERN.fullmatch(sport):
            raise ValidationError(f"invalid sport: {sport!r}")
        api_key = self._api_key_source()
        if not api_key:
            raise MissingOddsApiKeyError("SPORTSNEURD_THEODDSAPI_KEY is not set")
        code = sport.upper()
        job_id = str(uuid.uuid4())
        outcome, message = Outcome.FAILED, "Stopped. unexpected error"
        self._status.start_run(RunType.ODDS_DOWNLOAD, code, job_id)
        try:
            outcome, message = self._run(code)
        except OddsApiError as error:
            outcome, message = Outcome.FAILED, f"Stopped. {error}"
        finally:
            self._status.set_result(job_id, message)
            self._status.end_run(job_id, outcome)
        return OddsDownloadResult(job_id, code, outcome, message)

    def _run(self, code: str) -> tuple[Outcome, str]:
        odds_key = ODDS_SPORT_KEYS.get(code)
        if odds_key is None or odds_key not in self._sport_keys():
            return Outcome.FAILED, f"NO ODDS SPORT KEY FOR {code}"

        path = self._next_odds_path(code)
        _, events = self._get(f"/v4/sports/{odds_key}/odds", dict(ODDS_REQUEST_PARAMS))
        latest = self._latest_odds_path(code)
        if latest is not None:
            existing = _parse_list(latest.read_bytes(), latest.name)
            current = latest_update(existing)
            incoming = latest_update(events)
            new_spreads = _spread_events(events) - _spread_events(existing)
            if current is not None and (
                incoming is None
                or incoming < current
                or (incoming == current and not new_spreads)
            ):
                return Outcome.COMPLETED, (
                    f"Kept existing odds file {latest.name}; the response is not newer."
                )
        _write_atomic(path, _pretty(events))
        if not events:
            return Outcome.COMPLETED, NO_ODDS_AVAILABLE
        return (
            Outcome.COMPLETED,
            f"Finished. {len(events)} events written to {path.name}.",
        )

    def _odds_files_today(self, code: str) -> list[tuple[int, Path]]:
        folder = self._resource_root / code / "data" / "odds"
        prefix = f"TheOddsAPI_{self._today():%Y%m%d}_"
        found = []
        if folder.exists():
            for path in folder.glob(f"{prefix}*.json"):
                digits = path.stem.removeprefix(prefix)
                if digits.isdigit():
                    found.append((int(digits), path))
        return sorted(found)

    def _latest_odds_path(self, code: str) -> Path | None:
        files = self._odds_files_today(code)
        return files[-1][1] if files else None

    def _next_odds_path(self, code: str) -> Path:
        files = self._odds_files_today(code)
        sequence = files[-1][0] + 1 if files else 1
        folder = self._resource_root / code / "data" / "odds"
        return folder / f"TheOddsAPI_{self._today():%Y%m%d}_{sequence:03d}.json"

    def _sport_keys(self) -> set[str]:
        path = self._resource_root / ODDS_SPORTS_FILE_NAME
        if path.exists():
            sports = _parse_list(path.read_bytes(), path.name)
        else:
            _, sports = self._get("/v4/sports/", {})
            _write_atomic(path, _pretty(sports))
        return {str(entry.get("key")) for entry in sports if isinstance(entry, dict)}

    def _get(self, path: str, params: dict[str, str]) -> tuple[bytes, list[Any]]:
        request_params = {**params, "apiKey": self._api_key_source() or ""}
        try:
            with httpx.Client(
                base_url=ODDS_API_BASE_URL,
                transport=self._transport,
                timeout=ODDS_REQUEST_TIMEOUT_SECONDS,
            ) as client:
                response = client.get(path, params=request_params)
        except httpx.TransportError as error:
            raise OddsApiError(
                f"The Odds API request failed: {type(error).__name__}"
            ) from None
        if response.status_code != 200:
            raise OddsApiError(f"The Odds API returned HTTP {response.status_code}")
        return response.content, _parse_list(response.content, path)


def _pretty(parsed: list[Any]) -> bytes:
    return (json.dumps(parsed, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _parse_list(raw: bytes, source: str) -> list[Any]:
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        raise OddsApiError(f"{source} is not valid JSON") from None
    if not isinstance(parsed, list):
        raise OddsApiError(f"{source} is not a JSON list")
    return parsed


def _spread_events(events: list[Any]) -> set[str]:
    return {
        event["id"]
        for event in events
        if isinstance(event, dict) and isinstance(event.get("id"), str)
        for bookmaker in event.get("bookmakers") or []
        if isinstance(bookmaker, dict) and bookmaker.get("key") == "draftkings"
        for market in bookmaker.get("markets") or []
        if isinstance(market, dict) and market.get("key") == "spreads"
    }


def latest_update(node: Any) -> datetime | None:
    """Return the newest last_update at any depth, or None when there is none."""
    latest: datetime | None = None
    stack = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            value = current.get("last_update")
            if isinstance(value, str):
                stamp = datetime.fromisoformat(value)
                latest = stamp if latest is None or stamp > latest else latest
            stack.extend(current.values())
        elif isinstance(current, list):
            stack.extend(current)
    return latest


def _write_atomic(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_bytes(content)
    temporary.replace(path)
