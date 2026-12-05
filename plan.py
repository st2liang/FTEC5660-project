"""排期层：把判定结果变成"带日期的清单"。

规则：
- 只对 verdict=apply / confirm 的岗位排期；reject 不进入日程。
- 没有截止日的岗位不进入日程，单独进 needs_deadline 列表（对应 Q10 的"每岗约 10 秒"）。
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


def build_plan(rows: list[dict], today: dt.date | None = None) -> dict[str, Any]:
    """rows: [{id, company, title, verdict, deadline, ...}]"""
    today = today or dt.date.today()
    scheduled, needs_deadline, dropped = [], [], []

    for r in rows:
        verdict = r.get("verdict")
        if verdict == "reject":
            dropped.append(r)
            continue
        d = parse_deadline(r.get("deadline"), today)
        if d is None:
            needs_deadline.append(r)
            continue
        item = {**r, "due": d, "days_left": (d - today).days}
        item["expired"] = item["days_left"] < 0
        item["urgency"] = (
            "expired" if item["days_left"] < 0
            else "this week" if item["days_left"] <= 7
            else "later"
        )
        scheduled.append(item)

    scheduled.sort(key=lambda x: (x["expired"], x["due"], 0 if x["verdict"] == "apply" else 1))

    for i, item in enumerate(scheduled, 1):
        item["rank"] = i

    # 冲突检测：同日 ≥2，或与下一条间隔 ≤1 天
    for i, item in enumerate(scheduled):
        conflict = None
        if i + 1 < len(scheduled):
            gap = (scheduled[i + 1]["due"] - item["due"]).days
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
        "expired": sum(1 for x in scheduled if x["expired"]),
    }
    return {"scheduled": scheduled, "needs_deadline": needs_deadline, "dropped": dropped, "counts": counts}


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
        summary = f"Apply: {item.get('company','')} — {item.get('title','')}".strip(" —")
        desc = f"verdict={item['verdict']}; deadline={item['due'].isoformat()}"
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
