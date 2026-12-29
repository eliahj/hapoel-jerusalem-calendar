import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import update_calendar as uc  # noqa: E402

FIXTURE = (ROOT / "tests" / "fixtures" / "schedule.html").read_text(encoding="utf-8")
MAPPINGS = yaml.safe_load((ROOT / "mappings.yaml").read_text(encoding="utf-8"))
SAVED = json.loads((ROOT / "tests" / "fixtures" / "games.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 12, 29, 14, 0, tzinfo=timezone.utc)
LATER = datetime(2026, 12, 30, 5, 0, tzinfo=timezone.utc)
# Upcoming games on the site's page.
LE_MANS = 'data-start="2026-12-30T19:00:00+00:00"'
RISHON = 'data-start="2027-01-02T17:15:00+00:00"'


def matched(page=FIXTURE, store=SAVED):
    return {g.uid: g for g in uc.match_games(uc.parse_schedule(page, 2027, MAPPINGS), store)}


@pytest.fixture(scope="module")
def games():
    return matched()


def unfold(calendar: str) -> list[str]:
    return calendar.replace("\r\n ", "").split("\r\n")


def run_in(tmp_path, page=FIXTURE, now=NOW):
    """Run against a copy of the saved games, as on GitHub."""
    store, ics = tmp_path / "games.json", tmp_path / "cal.ics"
    if not store.exists():
        store.write_text(json.dumps(SAVED), encoding="utf-8")
    changed = uc.run(page, now, store, ics, ROOT / "mappings.yaml")
    return changed, store, ics


def saved_games(store):
    return json.loads(store.read_text(encoding="utf-8"))["games"]


def edit_row(page, start, old, new):
    """Change one game's row, found by its start time."""
    position = page.index(start)
    assert old in page[position:]
    return page[:position] + page[position:].replace(old, new, 1)


def test_reads_only_this_season():
    assert FIXTURE.count('data-season-year="2025/26"') == 14
    assert len(uc.parse_schedule(FIXTURE, 2027, MAPPINGS)) == 46


def test_every_game_matches_a_saved_one(games):
    assert len(games) == 46 and set(games) <= set(SAVED["games"])


def test_site_names_are_all_known():
    names = {game.opponent for game in uc.parse_schedule(FIXTURE, 2027, MAPPINGS)}
    assert names <= {game["opponent"] for game in SAVED["games"].values()}


def test_matched_game_keeps_saved_details(games):
    game = games["26726-5"]
    assert (game.date, game.time, game.channel) == ("2027-01-02", "19:15", "5MAX")
    assert game.competition == "ליגת Winner סל, מחזור 12"
    assert not game.is_home and game.site_venue == 'בית מכבי, ראשל"צ'


def test_time_not_final(games):
    game = games["26743-5"]
    assert game.time is None and game.competition == "ליגת Winner סל"


def test_israel_summer_time():
    page = edit_row(FIXTURE, 'data-start="2027-05-02', "טרם נקבע", "18:00")
    assert matched(page)["26833-5"].time == "18:00"


def test_new_result_is_saved_with_the_home_score_last():
    page = FIXTURE.replace(
        'data-event-status="not_started"', 'data-event-status="finished"', 1
    )
    page = edit_row(page, LE_MANS, "21:00", "90 : 80")
    assert matched(page)["10006-1012"].score == "80:90"


def test_live_score_is_not_a_result():
    page = edit_row(FIXTURE, LE_MANS, "21:00", "40 : 38")
    assert matched(page)["10006-1012"].score is None


def test_saved_results_agree_with_the_site():
    saved = {game["date"]: game["score"] for game in SAVED["games"].values()}
    results = [g for g in uc.parse_schedule(FIXTURE, 2027, MAPPINGS) if g.score]
    assert len(results) == 28
    # Two neutral friendlies list the teams the other way round.
    neutral = {"2026-09-12", "2026-09-13"}
    assert all(saved[g.date] == g.score for g in results if g.date not in neutral)


@pytest.mark.parametrize(
    "uid, title",
    [
        ("26811-5", 'מכבי ת"א בארנה'),  # home league, no venue on the site
        ("26662-5", 'הפועל ת"א בדרייב אין | 5SPORT'),  # the example from the request
        ("26750-5", "הפועל אילת באילת"),
        ("9972-1012", "אריס סלוניקי בבלגרד | ספורט 1"),  # home EuroCup
        ("9981-1012", "רוסטוק בחוץ | ספורט 1"),  # away EuroCup; sponsor dropped
        ("10001-1012", "ריגה זלי בחוץ | ספורט 1"),  # away EuroCup
        ("9991-1012", "צדביטה אולימפיה בבלגרד | ספורט 1"),
        ("26763-5", "הפועל העמק בגן נר"),  # non-breaking space in the site's name
        ("26844-10", 'מכבי ת"א בחולון | 5SPORT'),  # neutral cup venue beats the opponent's home
    ],
)
def test_titles(games, uid, title):
    assert uc.format_title(games[uid], MAPPINGS) == title


def test_away_eurocup_keeps_real_location_in_the_event(games):
    assert uc.resolve_venue(games["9981-1012"], MAPPINGS) == ("ברוסטוק", "רוסטוק")


def test_away_eurocup_without_known_venue_still_says_away():
    game = uc.Game("1-1012", "2026-12-01", None, "יורוקאפ", False, "קבוצה חדשה", "", None, None)
    assert uc.format_title(game, MAPPINGS) == "קבוצה חדשה בחוץ"


def test_unknown_venue_falls_back_to_opponent_only():
    game = uc.Game("1-5", "2026-12-01", None, "ליגה", False, "קבוצה חדשה", "", None, None)
    assert uc.format_title(game, MAPPINGS) == "קבוצה חדשה"


def test_timed_game_uses_israel_time(tmp_path):
    _, _, ics = run_in(tmp_path)
    lines = unfold(ics.read_bytes().decode("utf-8"))
    start = lines.index("UID:game-26726-5@hapoel-jerusalem-calendar")
    event = lines[start:start + 10]
    assert "DTSTART;TZID=Asia/Jerusalem:20270102T191500" in event
    assert "DTEND;TZID=Asia/Jerusalem:20270102T211500" in event


def test_game_without_final_time_is_all_day(tmp_path):
    _, _, ics = run_in(tmp_path)
    lines = unfold(ics.read_bytes().decode("utf-8"))
    start = lines.index("UID:game-26743-5@hapoel-jerusalem-calendar")
    event = lines[start:start + 10]
    assert "DTSTART;VALUE=DATE:20270117" in event
    assert "DTEND;VALUE=DATE:20270118" in event


def test_lines_are_folded_to_75_bytes(tmp_path):
    _, _, ics = run_in(tmp_path)
    for line in ics.read_bytes().split(b"\r\n"):
        assert len(line) <= 75
        line.decode("utf-8")  # a fold must not split a Hebrew character


def test_second_run_changes_nothing(tmp_path):
    assert run_in(tmp_path)[0] is True
    changed, _, _ = run_in(tmp_path, now=LATER)
    assert changed is False


def test_moved_game_updates_the_same_event(tmp_path):
    _, store, _ = run_in(tmp_path)
    page = FIXTURE.replace(RISHON, 'data-start="2027-01-04T18:00:00+00:00"')
    run_in(tmp_path, page, LATER)
    after = saved_games(store)
    assert len(after) == len(SAVED["games"])
    game = after["26726-5"]
    assert (game["date"], game["time"]) == ("2027-01-04", "20:00")
    assert game["channel"] is None  # It may be broadcast elsewhere on the new day.
    assert game["sequence"] == SAVED["games"]["26726-5"]["sequence"] + 1


def test_new_time_on_the_same_day_keeps_the_channel():
    page = FIXTURE.replace(RISHON, 'data-start="2027-01-02T18:00:00+00:00"')
    game = matched(page)["26726-5"]
    assert (game.time, game.channel) == ("20:00", "5MAX")


def test_new_game_gets_a_stable_event(tmp_path):
    # A playoff game against an opponent already played twice.
    row = FIXTURE[FIXTURE.rindex('<div class="schedule-row"'):]
    page = FIXTURE + row.replace("2027-05-02", "2027-05-20")
    _, store, _ = run_in(tmp_path, page)
    assert saved_games(store)["2027-05-20-home"]["opponent"] == "הפועל חולון"
    moved = FIXTURE + row.replace("2027-05-02", "2027-05-21")
    run_in(tmp_path, moved, LATER)
    after = saved_games(store)
    assert after["2027-05-20-home"]["date"] == "2027-05-21"
    assert after["26833-5"]["date"] == "2027-05-02"
    # Another game taking the freed date must not reuse the first one's event.
    run_in(tmp_path, page + row.replace("2027-05-02", "2027-05-21"), LATER)
    assert len(saved_games(store)) == len(SAVED["games"]) + 2


def test_cancelled_game_is_removed(tmp_path):
    page = FIXTURE.replace('data-event-status="not_started"', 'data-event-status="cancelled"', 1)
    _, store, _ = run_in(tmp_path, page)
    assert "10006-1012" not in saved_games(store)


def test_past_games_missing_from_the_site_stay(tmp_path):
    _, store, _ = run_in(tmp_path)
    assert "10045-1005" in saved_games(store)


def test_empty_page_keeps_last_good_calendar(tmp_path):
    _, _, ics = run_in(tmp_path)
    before = ics.read_bytes()
    with pytest.raises(uc.ScheduleError):
        run_in(tmp_path, "<html></html>")
    assert ics.read_bytes() == before


def test_page_missing_most_upcoming_games_is_rejected(tmp_path):
    _, _, ics = run_in(tmp_path)
    before = ics.read_bytes()
    parts = FIXTURE.split('<div class="schedule-row"')
    with pytest.raises(uc.ScheduleError):
        run_in(tmp_path, '<div class="schedule-row"'.join(parts[:46]))
    assert ics.read_bytes() == before


def test_changed_layout_is_rejected():
    page = FIXTURE.replace('class="schedule-row__center"', 'class="middle"')
    with pytest.raises(uc.ScheduleError):
        uc.parse_schedule(page, 2027, MAPPINGS)


def test_season_changes_in_august():
    assert uc.current_season(date(2026, 11, 5)) == 2027
    assert uc.current_season(date(2027, 5, 1)) == 2027
    assert uc.current_season(date(2027, 8, 1)) == 2028
