"""Sport-neutral home and away win ratios from BDL team games files."""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from sportsneurd.domain.errors import ValidationError

GAMES_FILE_PREFIX = "games_"
FINAL_STATE = "final"

Game = Mapping[str, object]


@dataclass(frozen=True)
class GameFields:
    """JSON keys that differ between BDL sport exports."""

    home_score: str = "home_team_score"
    away_score: str = "visitor_team_score"
    team_name: str = "full_name"


NCAABB_GAME_FIELDS = GameFields(
    home_score="home_score", away_score="away_score", team_name="college"
)


def load_games(path: Path) -> list[Game]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValidationError(f"cannot read {path}: {error}") from error
    games = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(games, list):
        raise ValidationError(f"{path}: expected top-level 'data' list")
    return games


def _side(game: Game, key: str) -> Mapping[str, object]:
    side = game.get(key)
    if not isinstance(side, Mapping):
        raise ValidationError(f"game is missing '{key}' object: {game!r}")
    return side


def _score(game: Game, key: str) -> int:
    value = game.get(key)
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValidationError(f"final game has non-integer '{key}': {game!r}")
    return value


def _ratio(wins: int, losses: int) -> float:
    total = wins + losses
    return wins / total if total > 0 else 0.0


def home_away_ratios(
    games: Sequence[Game],
    abbreviation: str,
    *,
    exclude_equal_scores: bool = False,
    fields: GameFields = GameFields(),
) -> tuple[float, float]:
    """Return (home W/(W+L), away W/(W+L)) using only final games.

    When ``exclude_equal_scores`` is true, final games with equal scores are
    skipped for both teams.
    """
    home_wins = home_losses = away_wins = away_losses = 0
    for game in games:
        if game.get("status_state") != FINAL_STATE:
            continue
        home = _side(game, "home_team")
        visitor = _side(game, "visitor_team")
        home_score = _score(game, fields.home_score)
        visitor_score = _score(game, fields.away_score)
        if exclude_equal_scores and home_score == visitor_score:
            continue
        if home.get("abbreviation") == abbreviation:
            if home_score > visitor_score:
                home_wins += 1
            else:
                home_losses += 1
        elif visitor.get("abbreviation") == abbreviation:
            if visitor_score > home_score:
                away_wins += 1
            else:
                away_losses += 1
    return _ratio(home_wins, home_losses), _ratio(away_wins, away_losses)


def _team_name(games: Sequence[Game], abbreviation: str, path: Path, key: str) -> str:
    for game in games:
        for side_key in ("home_team", "visitor_team"):
            side = _side(game, side_key)
            if side.get("abbreviation") == abbreviation:
                name = side.get(key)
                if isinstance(name, str) and name.strip():
                    return name
    raise ValidationError(f"{path}: no game identifies team {abbreviation!r}")


def read_team_games_ratios(
    directory: Path,
    canonicalize: Callable[[str], str],
    *,
    exclude_equal_scores: bool = False,
    fields: GameFields = GameFields(),
) -> dict[str, tuple[float, float]]:
    """Map each canonical team name in a season directory to its ratios.

    Each team's file is ``games_<ABBREVIATION>.json``. The team name is taken
    from the games themselves (``fields.team_name``) and passed through
    ``canonicalize``.
    """
    ratios: dict[str, tuple[float, float]] = {}
    for path in sorted(directory.glob(f"{GAMES_FILE_PREFIX}*.json")):
        abbreviation = path.stem[len(GAMES_FILE_PREFIX) :]
        games = load_games(path)
        team = canonicalize(
            _team_name(games, abbreviation, path, fields.team_name)
        )
        if team in ratios:
            raise ValidationError(f"{directory}: duplicate games file for {team!r}")
        ratios[team] = home_away_ratios(
            games,
            abbreviation,
            exclude_equal_scores=exclude_equal_scores,
            fields=fields,
        )
    return ratios
