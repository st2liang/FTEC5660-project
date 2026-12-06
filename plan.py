"""排期层：把判定结果变成"带日期的清单"。

规则：
- 只对 verdict=apply / confirm 的岗位排期；reject 不进入日程。
- 没有截止日的岗位默认不进入日程，单独进 needs_deadline 列表（对应 Q10 的"每岗约 10 秒"）。
- 传入 rolling_days 时启用"两类排期"：多数 JobsDB 岗位是滚动招聘、正文不写截止日，
  这类岗位按"录入日 + rolling_days"给出建议投递日（bucket=rolling），与写明截止日的
  年度项目（bucket=deadline）放在同一张日程里；建议投递日早于今天的按今天算。
- 冲突只在一个集合内计算：同日 ≥2 个，或相邻截止日间隔 ≤1 天。
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any

import pandas as pd

_CN_DATE = re.compile(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日")
_ISO = re.compile(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})")

# 不参与排期的字符串
_NULLISH = {"", "not stated", "n/a", "na", "none", "unknown", "-", "tbc"}


def parse_deadline(value: Any, today: dt.date | None = None) -> dt.date | None:
    """解析截止日；解析不了返回 None。"""
    today = today or dt.date.today()
    if value is None:
        return None
    s = str(value).strip()
    if s.lower() in _NULLISH:
        return None

    m = _ISO.search(s)
    if m:
        try:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None

    m = _CN_DATE.search(s)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        year = today.year
        try:
            d = dt.date(year, month, day)
        except ValueError:
            return None
        # 已过去的日期按明年算（招聘季跨年）
        if d < today - dt.timedelta(days=120):
            try:
                d = dt.date(year + 1, month, day)
            except ValueError:
                return None
        return d

    ts = pd.to_datetime(s, dayfirst=True, errors="coerce")
    if pd.isna(ts):
        return None
    return ts.date()


def _added_date(r: dict, today: dt.date) -> dt.date:
    """录入日：优先取 added / crawled_at，解析不了就用今天。"""
    for key in ("added", "crawled_at"):
        v = r.get(key)
        if v:
            ts = pd.to_datetime(str(v), errors="coerce")
            if not pd.isna(ts):
                return ts.date()
    return today


def build_plan(rows: list[dict], today: dt.date | None = None,
               rolling_days: int | None = None, per_day: int | None = None) -> dict[str, Any]:
    """rows: [{id, company, title, verdict, deadline, crawled_at?, ...}]"""
    today = today or dt.date.today()
    scheduled, needs_deadline, dropped = [], [], []

    for r in rows:
        verdict = r.get("verdict")
        if verdict == "reject":
            dropped.append(r)
            continue
        d = parse_deadline(r.get("deadline"), today)
        bucket = "deadline"
        if d is None:
            if rolling_days is None:
                needs_deadline.append(r)
                continue
            bucket = "rolling"
            d = max(_added_date(r, today) + dt.timedelta(days=int(rolling_days)), today)
        item = {**r, "due": d, "days_left": (d - today).days, "bucket": bucket}
        item["expired"] = item["days_left"] < 0
        item["urgency"] = (
            "expired" if item["days_left"] < 0
            else "this week" if item["days_left"] <= 7
            else "later"
        )
        scheduled.append(item)

    if per_day:
        _spread_rolling(scheduled, today, int(per_day))

    scheduled.sort(key=lambda x: (x["expired"], x["due"], x["bucket"] != "deadline",
                                  0 if x["verdict"] == "apply" else 1))

    for i, item in enumerate(scheduled, 1):
        item["rank"] = i

    # 冲突检测：只在写明截止日的岗位之间算（建议投递日本来就可以挪）
    fixed = [x for x in scheduled if x["bucket"] == "deadline"]
    for x in scheduled:
        x["conflict"] = None
    for i, item in enumerate(fixed):
        conflict = None
        if i + 1 < len(fixed):
            gap = (fixed[i + 1]["due"] - item["due"]).days
            if gap == 0:
                conflict = "same-day"
            elif gap == 1:
                conflict = "back-to-back"
        item["conflict"] = conflict

    counts = {
        "scheduled": len(scheduled),
        "needs_deadline": len(needs_deadline),
        "dropped": len(dropped),
        "same_day": sum(1 for x in scheduled if x["conflict"] == "same-day"),
        "rolling": sum(1 for x in scheduled if x["bucket"] == "rolling"),
        "late": sum(1 for x in scheduled if x.get("late")),
        "expired": sum(1 for x in scheduled if x["expired"]),
    }
    return {"scheduled": scheduled, "needs_deadline": needs_deadline, "dropped": dropped, "counts": counts}


def _spread_rolling(items: list[dict], today: dt.date, per_day: int) -> None:
    """按每日投递上限给滚动招聘岗位排日子。

    写明截止日的岗位先占位；滚动岗位按"可投优先、录入早的优先"依次放到
    今天起第一个还有空位的日子。排到了建议投递日之后的标 late。
    """
    load: dict[dt.date, int] = {}
    for x in items:
        if x["bucket"] == "deadline":
            load[x["due"]] = load.get(x["due"], 0) + 1
    rolling = [x for x in items if x["bucket"] == "rolling"]
    rolling.sort(key=lambda x: (0 if x["verdict"] == "apply" else 1, x["due"]))
    for x in rolling:
        latest = x["due"]
        d = today
        while load.get(d, 0) >= per_day:
            d += dt.timedelta(days=1)
        load[d] = load.get(d, 0) + 1
        x["target"] = latest
        x["due"] = d
        x["days_left"] = (d - today).days
        x["late"] = d > latest
        x["urgency"] = "this week" if x["days_left"] <= 7 else "later"


def _ics_escape(s: str) -> str:
    return (s or "").replace("\\", "\\\\").replace(";", r"\;").replace(",", r"\,").replace("\n", r"\n")


def to_ics(plan: dict[str, Any], stamp: dt.datetime | None = None) -> str:
    stamp = stamp or dt.datetime.now()
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//FTEC5660//JD Triage//EN",
        "CALSCALE:GREGORIAN",
    ]
    for item in plan["scheduled"]:
        if item["expired"]:
            continue
        d = item["due"].strftime("%Y%m%d")
        uid = f"{item.get('id', 'x')}-{d}@jd-triage"
        verb = "Target" if item.get("bucket") == "rolling" else "Apply"
        summary = f"{verb}: {item.get('company','')} — {item.get('title','')}".strip(" —")
        kind = "suggested apply-by (rolling)" if item.get("bucket") == "rolling" else "deadline"
        desc = f"verdict={item['verdict']}; {kind}={item['due'].isoformat()}"
        if item.get("conflict"):
            desc += f"; conflict={item['conflict']}"
        lines += [
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{stamp.strftime('%Y%m%dT%H%M%SZ')}",
            f"DTSTART;VALUE=DATE:{d}",
            f"SUMMARY:{_ics_escape(summary)}",
            f"DESCRIPTION:{_ics_escape(desc)}",
            "BEGIN:VALARM",
            "TRIGGER:-P3D",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{_ics_escape('Apply within 3 days: ' + summary)}",
            "END:VALARM",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines)
