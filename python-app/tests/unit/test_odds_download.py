"""Unit tests for the The Odds API odds download service."""

import json
import logging
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from sportsneurd.application.odds_download import (
    MissingOddsApiKeyError,
    OddsDownloadService,
)
from sportsneurd.domain.errors import ValidationError
from sportsneurd.status import Outcome, RunType

API_KEY = "secret-key-123"
TODAY = date(2026, 12, 21)
ODDS_PREFIX = "TheOddsAPI_20261221_"
SPORTS_BODY = json.dumps(
    [
        {"key": "basketball_nba", "title": "NBA"},
        {"key": "americanfootball_nfl", "title": "NFL"},
    ]
).encode()
EVENTS_BODY = json.dumps(
    [{"id": "game-1", "sport_key": "basketball_nba", "bookmakers": []}]
).encode()


class FakeStatus:
    def __init__(self) -> None:
        self.started: list[tuple[RunType, str, str]] = []
        self.results: dict[str, str] = {}
        self.ended: dict[str, Outcome] = {}

    def start_run(
        self, run_type: RunType, sport: str, correlation_id: str, **_: Any
    ) -> None:
        self.started.append((run_type, sport, correlation_id))

    def set_result(self, correlation_id: str, result: str) -> None:
        self.results[correlation_id] = result

    def end_run(self, correlation_id: str, outcome: Outcome) -> None:
        self.ended[correlation_id] = outcome


class FakeApi:
    def __init__(
        self,
        *,
        sports: bytes = SPORTS_BODY,
        odds: bytes = EVENTS_BODY,
        odds_status: int = 200,
    ) -> None:
        self.sports = sports
        self.odds = odds
        self.odds_status = odds_status
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/v4/sports/":
            return httpx.Response(200, content=self.sports)
        return httpx.Response(self.odds_status, content=self.odds)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)


def _service(
    root: Path,
    api: FakeApi,
    status: FakeStatus | None = None,
    key: str | None = API_KEY,
) -> OddsDownloadService:
    return OddsDownloadService(
        resource_root=root,
        api_key=key,
        transport=api.transport(),
        today=lambda: TODAY,
        status=status if status is not None else FakeStatus(),
    )


def _odds_path(root: Path, sport: str = "NBA", sequence: int = 1) -> Path:
    return root / sport / "data" / "odds" / f"{ODDS_PREFIX}{sequence:03d}.json"


def _pretty(body: bytes) -> bytes:
    return (json.dumps(json.loads(body), indent=2, ensure_ascii=False) + "\n").encode()


def _odds_body(last_update: str) -> bytes:
    return json.dumps(
        [
            {
                "id": "game-1",
                "sport_key": "basketball_nba",
                "bookmakers": [{"key": "draftkings", "last_update": last_update}],
            }
        ]
    ).encode()


def _market_level_body(last_update: str) -> bytes:
    return json.dumps(
        [
            {
                "id": "game-1",
                "sport_key": "basketball_nba",
                "bookmakers": [
                    {
                        "key": "draftkings",
                        "markets": [{"key": "h2h", "last_update": last_update}],
                    }
                ],
            }
        ]
    ).encode()


def test_downloads_sports_file_and_odds_with_draftkings_markets_american(
    tmp_path: Path,
) -> None:
    api = FakeApi()
    result = _service(tmp_path, api).download("NBA")

    assert result.outcome is Outcome.COMPLETED
    assert (tmp_path / "TheOddsAPI_Sports.json").read_bytes() == _pretty(SPORTS_BODY)
    assert _odds_path(tmp_path).read_bytes() == _pretty(EVENTS_BODY)
    odds_request = api.requests[-1]
    assert odds_request.url.path == "/v4/sports/basketball_nba/odds"
    params = dict(odds_request.url.params)
    assert params == {
        "apiKey": API_KEY,
        "regions": "us",
        "markets": "h2h,spreads",
        "bookmakers": "draftkings",
        "oddsFormat": "american",
        "dateFormat": "iso",
        "includeLinks": "true",
        "includeSids": "true",
    }


def test_existing_sports_file_is_used_without_fetching_it(tmp_path: Path) -> None:
    (tmp_path / "TheOddsAPI_Sports.json").write_bytes(SPORTS_BODY)
    api = FakeApi()

    _service(tmp_path, api).download("NFL")

    assert [request.url.path for request in api.requests] == [
        "/v4/sports/americanfootball_nfl/odds"
    ]


def test_sport_without_odds_key_is_reported_and_not_fetched(tmp_path: Path) -> None:
    api = FakeApi()

    result = _service(tmp_path, api).download("MLB")

    assert result.outcome is Outcome.FAILED
    assert result.message == "NO ODDS SPORT KEY FOR MLB"
    assert api.requests == []
    assert not _odds_path(tmp_path, "MLB").exists()


def test_empty_odds_response_writes_empty_array_and_reports_no_odds(
    tmp_path: Path,
) -> None:
    api = FakeApi(odds=b"[]")

    result = _service(tmp_path, api).download("NBA")

    assert result.outcome is Outcome.COMPLETED
    assert result.message == "NO ODDS AVAILABLE"
    assert json.loads(_odds_path(tmp_path).read_bytes()) == []


def test_empty_odds_response_keeps_existing_odds_file(tmp_path: Path) -> None:
    existing = _odds_body("2026-12-22T10:00:00Z")
    _odds_path(tmp_path).parent.mkdir(parents=True)
    _odds_path(tmp_path).write_bytes(existing)
    api = FakeApi(odds=b"[]")

    result = _service(tmp_path, api).download("NBA")

    assert result.outcome is Outcome.COMPLETED
    assert _odds_path(tmp_path).read_bytes() == existing
    assert not _odds_path(tmp_path, sequence=2).exists()


def test_newer_last_update_is_written_as_next_sequence_and_keeps_old_file(
    tmp_path: Path,
) -> None:
    old = _odds_body("2026-12-22T10:00:00Z")
    new = _odds_body("2026-12-22T15:00:00Z")
    _odds_path(tmp_path).parent.mkdir(parents=True)
    _odds_path(tmp_path).write_bytes(old)

    _service(tmp_path, FakeApi(odds=new)).download("NBA")

    assert _odds_path(tmp_path).read_bytes() == old
    assert _odds_path(tmp_path, sequence=2).read_bytes() == _pretty(new)


def test_last_update_not_newer_than_latest_file_writes_nothing(tmp_path: Path) -> None:
    existing = _odds_body("2026-12-22T15:00:00Z")
    _odds_path(tmp_path).parent.mkdir(parents=True)
    _odds_path(tmp_path).write_bytes(existing)

    _service(tmp_path, FakeApi(odds=_odds_body("2026-12-22T10:00:00Z"))).download("NBA")

    assert _odds_path(tmp_path).read_bytes() == existing
    assert not _odds_path(tmp_path, sequence=2).exists()


def test_equal_timestamp_saves_newly_available_spreads(tmp_path: Path) -> None:
    existing = json.loads(_market_level_body("2026-12-22T15:00:00Z"))
    incoming = json.loads(json.dumps(existing))
    incoming[0]["bookmakers"][0]["markets"].append(
        {"key": "spreads", "last_update": "2026-12-22T15:00:00Z"}
    )
    _odds_path(tmp_path).parent.mkdir(parents=True)
    _odds_path(tmp_path).write_text(json.dumps(existing), encoding="utf-8")

    _service(tmp_path, FakeApi(odds=json.dumps(incoming).encode())).download("NBA")

    assert json.loads(_odds_path(tmp_path, sequence=2).read_text()) == incoming


def test_last_update_below_event_level_counts_for_replacement(tmp_path: Path) -> None:
    old = _odds_body("2026-12-22T10:00:00Z")
    new = _market_level_body("2026-12-22T15:00:00Z")
    _odds_path(tmp_path).parent.mkdir(parents=True)
    _odds_path(tmp_path).write_bytes(old)

    _service(tmp_path, FakeApi(odds=new)).download("NBA")

    assert _odds_path(tmp_path, sequence=2).read_bytes() == _pretty(new)


def test_each_download_continues_the_day_sequence(tmp_path: Path) -> None:
    _odds_path(tmp_path).parent.mkdir(parents=True)
    _odds_path(tmp_path).write_bytes(_odds_body("2026-12-22T10:00:00Z"))
    _odds_path(tmp_path, sequence=2).write_bytes(_odds_body("2026-12-22T12:00:00Z"))

    _service(tmp_path, FakeApi(odds=_odds_body("2026-12-22T15:00:00Z"))).download("NBA")

    assert _odds_path(tmp_path, sequence=3).read_bytes() == _pretty(
        _odds_body("2026-12-22T15:00:00Z")
    )


def test_http_error_writes_no_file_and_does_not_expose_the_key(tmp_path: Path) -> None:
    api = FakeApi(odds_status=401)

    result = _service(tmp_path, api).download("NBA")

    assert result.outcome is Outcome.FAILED
    assert result.message == "Stopped. The Odds API returned HTTP 401"
    assert not _odds_path(tmp_path).exists()


def test_api_key_is_not_written_to_logs(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)

    _service(tmp_path, FakeApi()).download("NBA")

    assert API_KEY not in caplog.text


def test_missing_api_key_is_rejected_before_any_run_starts(tmp_path: Path) -> None:
    status = FakeStatus()

    with pytest.raises(MissingOddsApiKeyError):
        _service(tmp_path, FakeApi(), status, key=None).download("NBA")

    assert status.started == []


def test_invalid_sport_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        _service(tmp_path, FakeApi()).download("NB A")


def test_run_is_registered_and_ended_in_status(tmp_path: Path) -> None:
    status = FakeStatus()

    result = _service(tmp_path, FakeApi(), status).download("NBA")

    run_type, sport, correlation_id = status.started[0]
    assert run_type is RunType.ODDS_DOWNLOAD
    assert sport == "NBA"
    assert correlation_id == result.job_id
    assert status.ended[correlation_id] is Outcome.COMPLETED
    assert status.results[correlation_id] == result.message
