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
