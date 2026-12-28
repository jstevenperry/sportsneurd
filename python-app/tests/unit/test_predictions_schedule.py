import json
import os
from datetime import date, datetime
from pathlib import Path

import pytest

from sportsneurd.application.predictions import (
    load_h2h,
    load_schedule,
    predictions_source,
)
from sportsneurd.domain.errors import ValidationError


def _game(game_id, day, home, away, status="final", home_score=100, away_score=90):
    return {
        "id": game_id,
        "date": day,
        "status_state": status,
        "home_team": {"full_name": home, "abbreviation": home[:3].upper()},
        "visitor_team": {"full_name": away, "abbreviation": away[:3].upper()},
        "home_team_score": home_score if status == "final" else 0,
        "visitor_team_score": away_score if status == "final" else 0,
    }


def _write_season(root: Path, year: int, files: dict[str, list[dict]]) -> Path:
    directory = root / str(year)
    directory.mkdir(parents=True)
    for abbreviation, games in files.items():
        (directory / f"games_{abbreviation}.json").write_text(
            json.dumps({"data": games}), encoding="utf-8"
        )
    return directory


def _touch_csv(directory: Path, day: date) -> None:
    csv = directory / "Team-Offense.csv"
    csv.write_text("x", encoding="utf-8")
    stamp = datetime(day.year, day.month, day.day, 12).timestamp()
    os.utime(csv, (stamp, stamp))


@pytest.fixture
def data_root(tmp_path: Path) -> Path:
    root = tmp_path / "data"
    root.mkdir()
    return root


def _season_2026(data_root: Path) -> Path:
    shared = [
        _game(1, "2026-10-21", "New Jersey Nets", "Boston Celtics"),
        _game(2, "2026-10-25", "Boston Celtics", "Miami Heat"),
        _game(3, "2026-11-01", "Boston Celtics", "Chicago Bulls", status="scheduled"),
        _game(4, "2026-12-01", "Miami Heat", "Boston Celtics", status="scheduled"),
    ]
    directory = _write_season(
        data_root,
        2026,
        {"BOS": shared, "MIA": shared[1:2] + shared[3:4]},
    )
    return directory


def _odds_event(
    commence: str, home: str, away: str, home_price: int, away_price: int
) -> dict:
    return {
        "commence_time": commence,
        "home_team": home,
        "away_team": away,
        "bookmakers": [
            {
                "key": "draftkings",
                "markets": [
                    {
                        "key": "h2h",
                        "outcomes": [
                            {"name": away, "price": away_price},
                            {"name": home, "price": home_price},
                        ],
                    }
                ],
            }
        ],
    }


def _write_odds(data_root: Path, stamp: str, events: list[dict]) -> None:
    directory = data_root / "odds"
    directory.mkdir(exist_ok=True)
    (directory / f"TheOddsAPI_{stamp}.json").write_text(
        json.dumps(events), encoding="utf-8"
    )


def test_h2h_maps_prices_to_home_and_away_by_team_name(data_root: Path) -> None:
    _write_odds(
        data_root,
        "20261025",
        [
            _odds_event(
                "2026-10-25T23:00:00Z", "Boston Celtics", "Miami Heat", -124, 104
            )
        ],
    )

    h2h = load_h2h(data_root / "odds", lambda name: name)

    assert h2h[(date(2026, 10, 25), "Boston Celtics", "Miami Heat")] == {
        "home": -124,
        "away": 104,
    }


def test_h2h_uses_the_eastern_game_date_for_utc_commence_times(data_root: Path) -> None:
    _write_odds(
        data_root,
        "20261025",
        [
            _odds_event(
                "2026-10-26T00:30:00Z", "Boston Celtics", "Miami Heat", -124, 104
            )
        ],
    )

    h2h = load_h2h(data_root / "odds", lambda name: name)

    assert (date(2026, 10, 25), "Boston Celtics", "Miami Heat") in h2h
    assert (date(2026, 10, 26), "Boston Celtics", "Miami Heat") not in h2h


def test_newest_odds_snapshot_wins(data_root: Path) -> None:
    event = ("2026-10-25T23:00:00Z", "Boston Celtics", "Miami Heat")
    _write_odds(data_root, "20261024", [_odds_event(*event, -110, -110)])
    _write_odds(data_root, "20261025", [_odds_event(*event, -150, 130)])

    h2h = load_h2h(data_root / "odds", lambda name: name)

    assert h2h[(date(2026, 10, 25), "Boston Celtics", "Miami Heat")] == {
        "home": -150,
        "away": 130,
    }


def test_missing_odds_folder_gives_no_prices(data_root: Path) -> None:
    assert load_h2h(data_root / "odds", lambda name: name) == {}


def test_only_odds_files_dated_on_or_after_since_are_read(data_root: Path) -> None:
    event = ("2026-10-25T23:00:00Z", "Boston Celtics", "Miami Heat")
    _write_odds(data_root, "20261023", [_odds_event(*event, -110, -110)])
    _write_odds(data_root, "20261024_001", [_odds_event(*event, -150, 130)])

    h2h = load_h2h(data_root / "odds", lambda name: name, since=date(2026, 10, 24))

    assert h2h[(date(2026, 10, 25), "Boston Celtics", "Miami Heat")] == {
        "home": -150,
        "away": 130,
    }
    assert (
        load_h2h(data_root / "odds", lambda name: name, since=date(2026, 10, 25)) == {}
    )


def test_game_missing_from_a_later_sequence_file_is_kept_from_an_earlier_one(
    data_root: Path,
) -> None:
    dropped = ("2026-10-26T23:00:00Z", "Boston Celtics", "Miami Heat")
    kept = ("2026-10-27T23:00:00Z", "Denver Nuggets", "Dallas Mavericks")
    _write_odds(
        data_root,
        "20261025_001",
        [_odds_event(*dropped, -110, -110), _odds_event(*kept, -120, 100)],
    )
    _write_odds(data_root, "20261025_002", [_odds_event(*kept, -130, 110)])

    h2h = load_h2h(data_root / "odds", lambda name: name)

    assert h2h[(date(2026, 10, 26), "Boston Celtics", "Miami Heat")] == {
        "home": -110,
        "away": -110,
    }
    assert h2h[(date(2026, 10, 27), "Denver Nuggets", "Dallas Mavericks")] == {
        "home": -130,
        "away": 110,
    }


def test_bookmaker_and_outcome_links_are_kept_when_present(data_root: Path) -> None:
    event = _odds_event(
        "2026-10-26T00:30:00Z", "Boston Celtics", "Miami Heat", -124, 104
    )
    event["bookmakers"][0]["link"] = "https://sportsbook.example/event"
    outcomes = event["bookmakers"][0]["markets"][0]["outcomes"]
    for outcome in outcomes:
        if outcome["name"] == "Boston Celtics":
            outcome["link"] = "https://sportsbook.example/bos"
    _write_odds(data_root, "20261025", [event])

    h2h = load_h2h(data_root / "odds", lambda name: name)

    assert h2h[(date(2026, 10, 25), "Boston Celtics", "Miami Heat")] == {
        "home": -124,
        "away": 104,
        "event_link": "https://sportsbook.example/event",
        "home_link": "https://sportsbook.example/bos",
    }


@pytest.mark.parametrize("snapshot_day", ["20261025", "20261020"])
def test_schedule_uses_snapshots_from_before_the_odds_cutoff(
    data_root: Path, snapshot_day: str
) -> None:
    _season_2026(data_root)
    recent = _odds_event(
        "2026-10-25T23:00:00Z", "Boston Celtics", "Miami Heat", -124, 104
    )
    recent["bookmakers"][0]["markets"].append(
        {
            "key": "spreads",
            "outcomes": [
                {"name": "Boston Celtics", "point": -5.5, "price": -110},
                {"name": "Miami Heat", "point": 5.5, "price": -105},
            ],
        }
    )
    upcoming = _odds_event(
        "2026-11-01T23:00:00Z", "Boston Celtics", "Chicago Bulls", -130, 110
    )
    _write_odds(data_root, snapshot_day, [recent, upcoming])

    schedule = predictions_source(
        lambda sport: str(data_root), {}, today=lambda: date(2026, 10, 27)
    )("NBA", 2)

    assert schedule["recent"][0]["h2h"] == {"home": -124, "away": 104}
    assert schedule["recent"][0]["spreads"] == {
        "home": -5.5,
        "away": 5.5,
        "home_price": -110,
        "away_price": -105,
    }
    assert schedule["upcoming"][0]["h2h"] == {"home": -130, "away": 110}


def test_schedule_loads_newest_available_spreads_independently_of_h2h(
    data_root: Path,
) -> None:
    _season_2026(data_root)
    recent = _odds_event(
        "2026-10-25T23:00:00Z", "Boston Celtics", "Miami Heat", -124, 104
    )
    recent["bookmakers"][0]["markets"].append(
        {
            "key": "spreads",
            "outcomes": [
                {
                    "name": "Miami Heat",
                    "point": 5.5,
                    "price": -105,
                    "link": "https://book/miami",
                },
                {
                    "name": "Boston Celtics",
                    "point": -5.5,
                    "price": -110,
                    "link": "https://book/boston",
                },
            ],
        }
    )
    upcoming = _odds_event(
        "2026-11-01T23:00:00Z", "Boston Celtics", "Chicago Bulls", -130, 110
    )
    upcoming["bookmakers"][0]["markets"] = [
        {
            "key": "spreads",
            "outcomes": [
                {"name": "Chicago Bulls", "point": 0.0, "price": -115},
                {"name": "Boston Celtics", "point": 0.0, "price": -105},
            ],
        }
    ]
    _write_odds(data_root, "20261025_001", [recent, upcoming])
    _write_odds(
        data_root,
        "20261026_002",
        [
            _odds_event(
                "2026-10-25T23:00:00Z", "Boston Celtics", "Miami Heat", -150, 130
            )
        ],
    )

    schedule = predictions_source(
        lambda sport: str(data_root), {}, today=lambda: date(2026, 10, 28)
    )("NBA", 7)
    recent_row = next(row for row in schedule["recent"] if row["id"] == 2)
    upcoming_row = next(row for row in schedule["upcoming"] if row["id"] == 3)

    assert recent_row["h2h"] == {"home": -150, "away": 130}
    assert recent_row["spreads"] == {
        "home": -5.5,
        "away": 5.5,
        "home_price": -110,
        "away_price": -105,
        "home_link": "https://book/boston",
        "away_link": "https://book/miami",
    }
    assert upcoming_row["h2h"] is None
    assert upcoming_row["spreads"] == {
        "home": 0.0,
        "away": 0.0,
        "home_price": -105,
        "away_price": -115,
    }
    assert schedule["recent"][0]["spreads"] is None


def test_utc_game_timestamp_matches_odds_on_the_eastern_date(data_root: Path) -> None:
    _write_season(
        data_root,
        2026,
        {
            "BOS": [
                _game(
                    5,
                    "2026-10-26T00:30:00.000Z",
                    "Boston Celtics",
                    "Miami Heat",
                    status="scheduled",
                )
            ]
        },
    )
    _write_odds(
        data_root,
        "20261025",
        [
            _odds_event(
                "2026-10-26T00:30:00Z", "Boston Celtics", "Miami Heat", -124, 104
            )
        ],
    )

    schedule = load_schedule(
        data_root,
        date(2026, 10, 25),
        0,
        lambda name: name,
        load_h2h(data_root / "odds", lambda name: name),
    )

    assert schedule["upcoming"][0]["date"] == "2026-10-25"
    assert schedule["upcoming"][0]["h2h"] == {"home": -124, "away": 104}


def test_schedule_rows_carry_h2h_or_none(data_root: Path) -> None:
    _season_2026(data_root)
    h2h = {
        (date(2026, 10, 25), "Boston Celtics", "Miami Heat"): {
            "home": -124,
            "away": 104,
        }
    }

    schedule = load_schedule(data_root, date(2026, 10, 28), 7, h2h=h2h)

    recent = {game["id"]: game for game in schedule["recent"]}
    upcoming = {game["id"]: game for game in schedule["upcoming"]}
    assert recent[2]["h2h"] == {"home": -124, "away": 104}
    assert recent[1]["h2h"] is None
    assert upcoming[3]["h2h"] is None


def test_selects_latest_season_that_has_started(data_root: Path) -> None:
    _write_season(data_root, 2025, {"BOS": [_game(9, "2025-10-22", "A", "B")]})
    _season_2026(data_root)

    schedule = load_schedule(data_root, date(2026, 10, 28), 7)

    assert schedule["tournamentYear"] == 2026


def test_off_season_keeps_the_completed_season(data_root: Path) -> None:
    _write_season(data_root, 2025, {"BOS": [_game(9, "2025-10-22", "A", "B")]})
    _season_2026(data_root)

    schedule = load_schedule(data_root, date(2027, 6, 1), 7)

    assert schedule["tournamentYear"] == 2026


def test_no_started_season_is_a_validation_error(data_root: Path) -> None:
    _season_2026(data_root)

    with pytest.raises(ValidationError):
        load_schedule(data_root, date(2026, 1, 1), 7)


def test_lookback_reaching_before_season_start_is_rejected(data_root: Path) -> None:
    _season_2026(data_root)

    with pytest.raises(ValidationError):
        load_schedule(data_root, date(2026, 10, 25), 7)


def test_lookback_on_season_start_is_accepted(data_root: Path) -> None:
    _season_2026(data_root)

    schedule = load_schedule(data_root, date(2026, 10, 28), 7)

    assert schedule["windowStart"] == "2026-10-21"


def test_recent_final_games_and_upcoming_games_are_split(data_root: Path) -> None:
    _season_2026(data_root)

    schedule = load_schedule(data_root, date(2026, 10, 28), 7)

    assert [game["id"] for game in schedule["recent"]] == [1, 2]
    assert [game["id"] for game in schedule["upcoming"]] == [3, 4]


def test_unplayed_games_before_today_are_not_upcoming(data_root: Path) -> None:
    _write_season(
        data_root,
        2026,
        {
            "BOS": [
                _game(1, "2026-10-21", "New Jersey Nets", "Boston Celtics"),
                _game(
                    5,
                    "2026-10-23",
                    "Boston Celtics",
                    "Chicago Bulls",
                    status="scheduled",
                ),
                _game(
                    6,
                    "2026-10-28",
                    "Boston Celtics",
                    "Miami Heat",
                    status="scheduled",
                ),
                _game(
                    7,
                    "2026-10-29",
                    "Boston Celtics",
                    "Chicago Bulls",
                    status="scheduled",
                ),
            ]
        },
    )

    schedule = load_schedule(data_root, date(2026, 10, 28), 7)

    assert [game["id"] for game in schedule["recent"]] == [1]
    assert [game["id"] for game in schedule["upcoming"]] == [6, 7]


def test_games_are_deduplicated_across_team_files(data_root: Path) -> None:
    _season_2026(data_root)

    schedule = load_schedule(data_root, date(2026, 10, 28), 7)

    ids = [game["id"] for game in schedule["recent"] + schedule["upcoming"]]
    assert sorted(ids) == [1, 2, 3, 4]


def test_team_names_are_canonicalized(data_root: Path) -> None:
    _season_2026(data_root)

    schedule = load_schedule(
        data_root,
        date(2026, 10, 28),
        7,
        canonical_team=lambda name: "Brooklyn Nets"
        if name == "New Jersey Nets"
        else name,
    )

    assert schedule["recent"][0]["homeTeam"] == "Brooklyn Nets"


def test_csv_newer_than_game_flags_recent_game_invalid(data_root: Path) -> None:
    directory = _season_2026(data_root)
    _touch_csv(directory, date(2026, 10, 27))

    schedule = load_schedule(data_root, date(2026, 10, 28), 7)

    flags = {game["id"]: game["invalid"] for game in schedule["recent"]}
    assert flags == {1: True, 2: True}


def test_csv_not_newer_than_game_is_valid(data_root: Path) -> None:
    directory = _season_2026(data_root)
    _touch_csv(directory, date(2026, 10, 21))

    schedule = load_schedule(data_root, date(2026, 10, 28), 7)

    flags = {game["id"]: game["invalid"] for game in schedule["recent"]}
    assert flags == {1: False, 2: False}


def test_schedule_reports_csv_and_bdl_data_dates(data_root: Path) -> None:
    directory = _season_2026(data_root)
    _touch_csv(directory, date(2026, 10, 27))
    for path in directory.glob("games_*.json"):
        stamp = datetime(2026, 10, 28, 12).timestamp()
        os.utime(path, (stamp, stamp))

    schedule = load_schedule(data_root, date(2026, 10, 28), 7)

    assert schedule["dataDate"] == "2026-10-27"
    assert schedule["bdlDataDate"] == "2026-10-28"


def test_schedule_reports_odds_data_date_in_eastern_time(data_root: Path) -> None:
    _season_2026(data_root)
    _write_odds(
        data_root,
        "20261028",
        [{"last_update": "2026-10-28T15:30:00Z", "bookmakers": []}],
    )

    schedule = load_schedule(data_root, date(2026, 10, 28), 7)

    assert schedule["oddsDataDate"] == "2026-10-28T11:30-04:00"


def test_odds_data_date_is_null_without_odds_files(data_root: Path) -> None:
    _season_2026(data_root)

    schedule = load_schedule(data_root, date(2026, 10, 28), 7)

    assert schedule["oddsDataDate"] is None


def test_data_date_check_is_skipped_after_season_end(data_root: Path) -> None:
    directory = _season_2026(data_root)
    _touch_csv(directory, date(2027, 5, 1))

    schedule = load_schedule(data_root, date(2027, 5, 2), 193)

    assert all(game["invalid"] is False for game in schedule["recent"])


def test_odds_match_a_game_whose_schedule_date_is_one_day_off(data_root: Path) -> None:
    _write_season(
        data_root,
        2026,
        {
            "LAC": [
                _game(
                    5,
                    "2026-10-26T00:30:00.000Z",
                    "Los Angeles Chargers",
                    "Kansas City Chiefs",
                    status="final",
                ),
                _game(
                    6,
                    "2027-01-03T05:00:00.000Z",
                    "Los Angeles Chargers",
                    "Kansas City Chiefs",
                    status="scheduled",
                ),
            ]
        },
    )
    _write_odds(
        data_root,
        "20261222",
        [
            _odds_event(
                "2027-01-03T01:00:00Z",
                "Los Angeles Chargers",
                "Kansas City Chiefs",
                -150,
                130,
            )
        ],
    )

    schedule = load_schedule(
        data_root,
        date(2027, 1, 2),
        1,
        lambda name: name,
        load_h2h(data_root / "odds", lambda name: name),
    )

    assert schedule["upcoming"][0]["h2h"] == {"home": -150, "away": 130}


def test_odds_more_than_one_day_from_the_game_do_not_match(data_root: Path) -> None:
    _write_season(
        data_root,
        2026,
        {
            "LAC": [
                _game(
                    5,
                    "2026-10-26T00:30:00.000Z",
                    "Los Angeles Chargers",
                    "Kansas City Chiefs",
                    status="final",
                ),
                _game(
                    6,
                    "2027-01-03T05:00:00.000Z",
                    "Los Angeles Chargers",
                    "Kansas City Chiefs",
                    status="scheduled",
                ),
            ]
        },
    )
    _write_odds(
        data_root,
        "20261222",
        [
            _odds_event(
                "2026-12-31T01:00:00Z",
                "Los Angeles Chargers",
                "Kansas City Chiefs",
                -150,
                130,
            )
        ],
    )

    schedule = load_schedule(
        data_root,
        date(2027, 1, 2),
        1,
        lambda name: name,
        load_h2h(data_root / "odds", lambda name: name),
    )

    assert schedule["upcoming"][0]["h2h"] is None


def test_final_ncaabb_game_with_home_score_keys_reports_scores():
    from sportsneurd.application.predictions import _row

    game = {
        "id": 1,
        "date": "2026-03-20T00:00:00.000Z",
        "status_state": "final",
        "home_team": {"full_name": "Duke Blue Devils"},
        "visitor_team": {"full_name": "Jacksonville Dolphins"},
        "home_score": 80,
        "away_score": 72,
    }

    row = _row(game, lambda name: name, {}, {})

    assert row["homeScore"] == 80
    assert row["awayScore"] == 72


def test_ncaabb_odds_and_bdl_names_match_after_normalizing_st():
    from sportsneurd.sports.ncaabb.team_names import normalize_team_name

    assert normalize_team_name("Florida St Seminoles") == normalize_team_name(
        "Florida State Seminoles"
    )
    assert normalize_team_name("San Diego St. Aztecs") == normalize_team_name(
        "San Diego State Aztecs"
    )
    assert normalize_team_name("Stetson Hatters") == "Stetson Hatters"


def test_ncaabb_schedule_names_come_from_college_through_aliases(tmp_path: Path):
    from sportsneurd.sports.ncaabb.team_names import ncaabb_team_key

    (tmp_path / "teams.json").write_text(
        json.dumps(
            {
                "data": [
                    {"full_name": "Pacific Tigers", "college": "Pacific"},
                    {"full_name": "UNLV Rebels", "college": "UNLV"},
                ]
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "SeasonData-Alias.csv").write_text(
        "name,alias\nNevada-Las Vegas\nNevada-Las Vegas,UNLV\n", encoding="utf-8"
    )
    _write_season(
        tmp_path,
        2026,
        {
            "PAC": [
                _game(
                    1,
                    "2026-11-25",
                    "Pacific Tigers",
                    "UNLV Rebels",
                    status="scheduled",
                )
            ]
        },
    )

    schedule = predictions_source(
        lambda sport: str(tmp_path),
        {},
        lambda: date(2026, 11, 25),
        team_keys={"NCAABB": ncaabb_team_key},
    )("NCAABB", 0)

    row = schedule["upcoming"][0]
    assert (row["homeTeam"], row["awayTeam"]) == ("Pacific", "Nevada-Las Vegas")


def test_ncaabb_odds_abbreviation_not_in_teams_json_matches_bdl_college(tmp_path: Path):
    from sportsneurd.sports.ncaabb.team_names import ncaabb_team_key

    (tmp_path / "teams.json").write_text(
        json.dumps(
            {
                "data": [
                    {
                        "full_name": "Florida State Seminoles",
                        "college": "Florida State",
                    },
                    {
                        "full_name": "San Diego State Aztecs",
                        "college": "San Diego State",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "SeasonData-Alias.csv").write_text("name,alias\n", encoding="utf-8")
    key = ncaabb_team_key(tmp_path)

    assert key("Florida St Seminoles") == "Florida State"
    assert key("Florida State Seminoles") == "Florida State"
    assert key("San Diego St. Aztecs") == "San Diego State"
    assert key("San Diego State Aztecs") == "San Diego State"
