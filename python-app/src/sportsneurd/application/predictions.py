"""Recent and upcoming games for the Predictions panel."""

import json
import os
import re
from collections.abc import Callable, Mapping
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sportsneurd.application.odds_download import latest_update
from sportsneurd.domain.errors import ValidationError

FINAL_STATE = "final"
DEFAULT_LOOKBACK_DAYS = 7
ODDS_FILE_PATTERN = "TheOddsAPI_*.json"
ODDS_FILE_DATE = re.compile(r"TheOddsAPI_(\d{8})")
ODDS_BOOKMAKER = "draftkings"
# Balldontlie game dates are Eastern, while The Odds API commence_time is UTC.
GAME_TIME_ZONE = ZoneInfo("America/New_York")

H2hPrices = dict[tuple[date, str, str], dict[str, object]]
SpreadPoints = dict[tuple[date, str, str], dict[str, object]]


def _identity(name: str) -> str:
    return name


def predictions_source(
    data_root: Callable[[str], str],
    canonical_team: Mapping[str, Callable[[str], str]],
    today: Callable[[], date] = date.today,
    team_keys: Mapping[str, Callable[[Path], Callable[[str], str]]] | None = None,
) -> Callable[[str, int], dict[str, object]]:
    """Return the per-sport schedule function used by the predictions route.

    ``team_keys`` builds a name mapper from the sport's data folder; it takes
    precedence over ``canonical_team`` for the same sport.
    """

    def schedule(sport: str, lookback_days: int) -> dict[str, object]:
        sport_data = Path(data_root(sport))
        make_key = (team_keys or {}).get(sport.upper())
        if make_key is not None:
            normalize = make_key(sport_data)
        else:
            normalize = canonical_team.get(sport.upper(), _identity)
        current = today()
        # A game's latest available odds may have been saved before the lookback.
        h2h, spreads = _load_odds(sport_data / "odds", normalize, None)
        return load_schedule(
            sport_data, current, lookback_days, normalize, h2h, spreads
        )

    return schedule


def load_h2h(
    odds_dir: Path,
    canonical_team: Callable[[str], str] = _identity,
    since: date | None = None,
) -> H2hPrices:
    """Return DraftKings h2h prices keyed by (Eastern game date, home, away).

    Each game uses the newest odds snapshot that lists it with a usable price.
    Files dated before ``since`` are skipped. A missing folder gives no prices.
    """
    return _load_odds(odds_dir, canonical_team, since)[0]


def _load_odds(
    odds_dir: Path,
    canonical_team: Callable[[str], str],
    since: date | None,
) -> tuple[H2hPrices, SpreadPoints]:
    h2h: H2hPrices = {}
    spreads: SpreadPoints = {}
    if not odds_dir.is_dir():
        return h2h, spreads
    for path in sorted(odds_dir.glob(ODDS_FILE_PATTERN), reverse=True):
        if not _dated_on_or_after(path, since):
            continue
        try:
            events = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise ValidationError(f"cannot read {path}: {error}") from error
        for event in events if isinstance(events, list) else []:
            for market, entries in (("h2h", h2h), ("spreads", spreads)):
                entry = _market_entry(event, canonical_team, market)
                if entry is not None:
                    entries.setdefault(entry[0], entry[1])
    return h2h, spreads


def _dated_on_or_after(path: Path, since: date | None) -> bool:
    if since is None:
        return True
    match = ODDS_FILE_DATE.match(path.name)
    if match is None:
        return False
    return datetime.strptime(match.group(1), "%Y%m%d").date() >= since


def _market_entry(
    event: object, canonical_team: Callable[[str], str], market: str
) -> tuple[tuple[date, str, str], dict[str, object]] | None:
    if not isinstance(event, Mapping):
        return None
    home_name = event.get("home_team")
    away_name = event.get("away_team")
    commence = event.get("commence_time")
    if not (isinstance(home_name, str) and isinstance(away_name, str)):
        return None
    if not isinstance(commence, str):
        return None
    prices = _market_values(event, home_name, away_name, market)
    if prices is None:
        return None
    game_day = datetime.fromisoformat(commence).astimezone(GAME_TIME_ZONE).date()
    key = (game_day, canonical_team(home_name), canonical_team(away_name))
    return key, prices


def _market_values(
    event: Mapping[str, object], home: str, away: str, market_key: str
) -> dict[str, object] | None:
    for bookmaker in event.get("bookmakers") or []:
        if not isinstance(bookmaker, Mapping) or bookmaker.get("key") != ODDS_BOOKMAKER:
            continue
        for market in bookmaker.get("markets") or []:
            if not isinstance(market, Mapping) or market.get("key") != market_key:
                continue
            field = "price" if market_key == "h2h" else "point"
            by_name = {
                outcome.get("name"): (outcome.get(field), outcome.get("price"))
                for outcome in market.get("outcomes") or []
                if isinstance(outcome, Mapping)
            }
            home_value, home_price = by_name.get(home, (None, None))
            away_value, away_price = by_name.get(away, (None, None))
            number_type = int if market_key == "h2h" else (int, float)
            if isinstance(home_value, number_type) and isinstance(
                away_value, number_type
            ):
                prices = {"home": home_value, "away": away_value}
                if market_key == "spreads":
                    for side, price in (
                        ("home", home_price),
                        ("away", away_price),
                    ):
                        if isinstance(price, (int, float)):
                            prices[f"{side}_price"] = price
                if market_key == "h2h":
                    _add_link(prices, "event_link", bookmaker.get("link"))
                _add_link(prices, "home_link", _outcome_link(market, home))
                _add_link(prices, "away_link", _outcome_link(market, away))
                return prices
    return None


def _outcome_link(market: Mapping[str, object], name: str) -> object:
    for outcome in market.get("outcomes") or []:
        if isinstance(outcome, Mapping) and outcome.get("name") == name:
            return outcome.get("link")
    return None


def _add_link(prices: dict[str, object], key: str, link: object) -> None:
    if isinstance(link, str) and link:
        prices[key] = link


def load_schedule(
    data_root: Path,
    today: date,
    lookback_days: int,
    canonical_team: Callable[[str], str] = _identity,
    h2h: H2hPrices | None = None,
    spreads: SpreadPoints | None = None,
) -> dict[str, object]:
    """Return the active season's recent and upcoming games.

    The active season is the latest season whose earliest game is on or
    before ``today``. The lookback window may not reach before its start.
    """
    if lookback_days < 0:
        raise ValidationError("lookbackDays cannot be negative")
    prices = h2h or {}
    points = spreads or {}
    year, games = _active_season(data_root, today)
    first_day = min(_day(game) for game in games)
    last_day = max(_day(game) for game in games)
    window_start = today - timedelta(days=lookback_days)
    if window_start < first_day:
        raise ValidationError(
            f"lookbackDays={lookback_days} reaches before the start of season "
            f"{year} ({first_day.isoformat()})"
        )
    season_ended = last_day < today
    data_date = _csv_data_date(data_root / str(year))
    bdl_date = _bdl_data_date(data_root / str(year))
    odds_date = _odds_data_date(data_root / "odds")

    recent = []
    upcoming = []
    for game in sorted(games, key=lambda item: (_day(item), item["id"])):
        day = _day(game)
        if game.get("status_state") == FINAL_STATE:
            if window_start <= day <= today:
                recent.append(
                    _row(game, canonical_team, prices, points)
                    | {"invalid": _is_invalid(data_date, day, season_ended)}
                )
        elif day >= today:
            upcoming.append(_row(game, canonical_team, prices, points))

    return {
        "tournamentYear": year,
        "today": today.isoformat(),
        "lookbackDays": lookback_days,
        "windowStart": window_start.isoformat(),
        "dataDate": data_date.isoformat() if data_date else None,
        "bdlDataDate": bdl_date.isoformat() if bdl_date else None,
        "oddsDataDate": odds_date,
        "recent": recent,
        "upcoming": upcoming,
    }


def _active_season(data_root: Path, today: date) -> tuple[int, list[dict]]:
    seasons = data_root.iterdir() if data_root.is_dir() else ()
    years = sorted(
        (int(entry.name) for entry in seasons if _is_season_dir(entry)),
        reverse=True,
    )
    for year in years:
        games = _season_games(data_root / str(year))
        if games and min(_day(game) for game in games) <= today:
            return year, games
    raise ValidationError(f"no season has started by {today.isoformat()}")


def _is_season_dir(entry: Path) -> bool:
    return entry.is_dir() and entry.name.isdecimal()


def _season_games(directory: Path) -> list[dict]:
    games: dict[object, dict] = {}
    for path in sorted(directory.glob("games_*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise ValidationError(f"cannot read {path}: {error}") from error
        for game in payload.get("data", []):
            games.setdefault(game["id"], game)
    return list(games.values())


def _day(game: Mapping[str, object]) -> date:
    value = str(game["date"])
    if len(value) == 10:
        return date.fromisoformat(value)
    return datetime.fromisoformat(value).astimezone(GAME_TIME_ZONE).date()


def _score(game: Mapping[str, object], side: str) -> object:
    """Read a final score; NCAABB games use ``home_score``/``away_score`` keys."""
    if side == "home":
        return game.get("home_team_score", game.get("home_score"))
    return game.get("visitor_team_score", game.get("away_score"))


def _row(
    game: Mapping[str, object],
    canonical_team: Callable[[str], str],
    h2h: H2hPrices,
    spreads: SpreadPoints,
) -> dict:
    final = game.get("status_state") == FINAL_STATE
    day = _day(game)
    home = canonical_team(_team_name(game, "home_team"))
    away = canonical_team(_team_name(game, "visitor_team"))
    return {
        "id": game["id"],
        "date": day.isoformat(),
        "homeTeam": home,
        "awayTeam": away,
        "homeScore": _score(game, "home") if final else None,
        "awayScore": _score(game, "visitor") if final else None,
        "h2h": _match_market(h2h, day, home, away),
        "spreads": _match_market(spreads, day, home, away),
    }


def _match_market(
    prices: H2hPrices, day: date, home: str, away: str
) -> dict | None:
    for offset in (0, -1, 1):
        match = prices.get((day + timedelta(days=offset), home, away))
        if match is not None:
            return match
    return None


def _team_name(game: Mapping[str, object], key: str) -> str:
    team = game.get(key)
    if not isinstance(team, Mapping) or not isinstance(team.get("full_name"), str):
        raise ValidationError(f"game is missing '{key}.full_name': {game!r}")
    return team["full_name"]


def _csv_data_date(directory: Path) -> date | None:
    return _latest_file_date(directory, "*.csv")


def _bdl_data_date(directory: Path) -> date | None:
    return _latest_file_date(directory, "games_*.json")


def _odds_data_date(odds_dir: Path) -> str | None:
    """Return the newest odds file's latest The Odds API timestamp in Eastern time."""
    if not odds_dir.is_dir():
        return None
    newest = max(
        odds_dir.glob(ODDS_FILE_PATTERN), default=None, key=lambda path: path.name
    )
    if newest is None:
        return None
    stamp = latest_update(json.loads(newest.read_text(encoding="utf-8")))
    if stamp is None:
        return None
    return stamp.astimezone(GAME_TIME_ZONE).isoformat(timespec="minutes")


def _latest_file_date(directory: Path, pattern: str) -> date | None:
    stamps = [os.path.getmtime(path) for path in directory.glob(pattern)]
    return datetime.fromtimestamp(max(stamps)).date() if stamps else None


def _is_invalid(data_date: date | None, game_day: date, season_ended: bool) -> bool:
    return not season_ended and data_date is not None and data_date > game_day
