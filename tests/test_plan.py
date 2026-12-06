import datetime as dt
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import plan as plan_mod

TODAY = dt.date(2026, 11, 28)


def test_parse_iso():
    assert plan_mod.parse_deadline("2026-12-05", TODAY) == dt.date(2026, 12, 5)


def test_parse_textual():
    assert plan_mod.parse_deadline("5 December 2026", TODAY) == dt.date(2026, 12, 5)


def test_parse_chinese_month_day():
    assert plan_mod.parse_deadline("12月05日", TODAY) == dt.date(2026, 12, 5)


def test_parse_missing():
    assert plan_mod.parse_deadline("not stated", TODAY) is None
    assert plan_mod.parse_deadline("", TODAY) is None


def test_reject_not_scheduled():
    rows = [{"id": "a", "verdict": "reject", "deadline": "2026-12-01"}]
    out = plan_mod.build_plan(rows, TODAY)
    assert out["counts"]["scheduled"] == 0
    assert out["counts"]["dropped"] == 1


def test_missing_deadline_goes_to_backlog():
    rows = [{"id": "a", "verdict": "apply", "deadline": "not stated"}]
    out = plan_mod.build_plan(rows, TODAY)
    assert out["counts"]["needs_deadline"] == 1


def test_same_day_conflict():
    rows = [
        {"id": "a", "verdict": "apply", "deadline": "2026-12-05"},
        {"id": "b", "verdict": "apply", "deadline": "2026-12-05"},
    ]
    out = plan_mod.build_plan(rows, TODAY)
    assert out["counts"]["same_day"] == 1
    assert out["scheduled"][0]["conflict"] == "same-day"


def test_ics_contains_event():
    rows = [{"id": "a", "verdict": "apply", "deadline": "2026-12-05", "company": "X", "title": "Y"}]
    out = plan_mod.build_plan(rows, TODAY)
    ics = plan_mod.to_ics(out)
    assert "BEGIN:VEVENT" in ics and "DTSTART;VALUE=DATE:20261205" in ics


def test_rolling_bucket_gets_target_date():
    rows = [
        {"id": "a", "verdict": "apply", "deadline": "not stated", "crawled_at": "2026-11-20"},
        {"id": "b", "verdict": "confirm", "deadline": "2026-12-03"},
    ]
    built = plan_mod.build_plan(rows, TODAY, rolling_days=14)
    by_id = {x["id"]: x for x in built["scheduled"]}
    assert by_id["a"]["bucket"] == "rolling"
    assert by_id["a"]["due"] == dt.date(2026, 12, 4)
    assert by_id["b"]["bucket"] == "deadline"
    assert built["needs_deadline"] == []
    assert built["counts"]["rolling"] == 1


def test_rolling_target_never_in_past():
    rows = [{"id": "a", "verdict": "apply", "deadline": "", "crawled_at": "2026-10-01"}]
    built = plan_mod.build_plan(rows, TODAY, rolling_days=14)
    assert built["scheduled"][0]["due"] == TODAY


def test_default_still_needs_deadline():
    rows = [{"id": "a", "verdict": "apply", "deadline": "not stated"}]
    assert len(plan_mod.build_plan(rows, TODAY)["needs_deadline"]) == 1


def test_rolling_spread_respects_daily_capacity():
    rows = [{"id": f"r{i}", "verdict": "apply", "deadline": "", "crawled_at": "2026-11-28"} for i in range(5)]
    rows.append({"id": "d", "verdict": "apply", "deadline": "2026-11-28"})
    built = plan_mod.build_plan(rows, TODAY, rolling_days=14, per_day=2)
    per_day = {}
    for x in built["scheduled"]:
        per_day[x["due"]] = per_day.get(x["due"], 0) + 1
    assert max(per_day.values()) <= 2
    assert per_day[TODAY] == 2  # 截止日岗位占 1 个位置
    assert all(not x.get("late") for x in built["scheduled"])
