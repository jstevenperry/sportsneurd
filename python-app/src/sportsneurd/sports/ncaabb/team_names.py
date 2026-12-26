import json
import re
from collections.abc import Callable
from pathlib import Path

from sportsneurd.sports.ncaabb.csv_repository import canonicalize_team, load_aliases

_ST_TOKEN = re.compile(r"\bSt\b")


def normalize_team_name(name: str) -> str:
    """Return a matching key: periods removed and the 'St' token expanded to 'State'.

    Odds sources write 'Florida St Seminoles'; balldontlie writes 'Florida State Seminoles'.
    Applied to both sides so either spelling produces the same key.
    """
    without_periods = name.replace(".", "").strip()
    return _ST_TOKEN.sub("State", without_periods)


def ncaabb_team_key(sport_data: Path) -> Callable[[str], str]:
    """Map a balldontlie or odds team name to its stats name.

    The team's ``college`` field from ``teams.json`` is passed through the alias
    file. Names not listed in ``teams.json`` (non-D1 teams) keep their normalized name.
    """
    aliases = load_aliases(sport_data / "SeasonData-Alias.csv")
    teams = json.loads((sport_data / "teams.json").read_text(encoding="utf-8"))["data"]
    college_by_name = {team["full_name"]: team["college"] for team in teams}
    college_by_normalized_name = {
        normalize_team_name(team["full_name"]): team["college"] for team in teams
    }

    def key(name: str) -> str:
        college = college_by_name.get(name)
        if college is None:
            college = college_by_normalized_name.get(normalize_team_name(name))
        if college is None:
            return normalize_team_name(name)
        return canonicalize_team(college, aliases)

    return key
