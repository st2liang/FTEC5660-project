"""本地存储：画像与“我的岗位”。

两样东西都只存在本机 data/ 目录（已被 .gitignore 排除）：
  data/profile.json  求职者画像——不发给模型，只在本地规则里用
  data/jobs.csv      用户录入的岗位 + 投递状态 + 人工改判
"""
from __future__ import annotations

import datetime as dt
import json

import pandas as pd

import demo
import rules as rules_mod
from i18n import T

PROFILE = demo.DATA / "profile.json"
JOBS = demo.USER_JOBS

COLS = ["id", "keyword", "company", "title", "url", "raw_text", "deadline", "crawled_at",
        "status", "applied_at", "override", "override_reason"]

STATUS_TODO, STATUS_APPLIED, STATUS_REMOVED = "todo", "applied", "removed"

DEFAULT_PROFILE = {**demo.PERSONAS[demo.DEFAULT_PERSONA], "rolling_days": 14, "per_day": 3}


# ---------------- 画像 ----------------

def load_profile() -> dict:
    if PROFILE.exists():
        try:
            return {**DEFAULT_PROFILE, **json.loads(PROFILE.read_text(encoding="utf-8"))}
        except (json.JSONDecodeError, OSError):
            pass
    return dict(DEFAULT_PROFILE)


def has_profile() -> bool:
    return PROFILE.exists()


def save_profile(p: dict) -> None:
    demo.DATA.mkdir(exist_ok=True)
    PROFILE.write_text(json.dumps(p, ensure_ascii=False, indent=2), encoding="utf-8")


def persona_of(p: dict) -> dict:
    """规则层只需要这几个字段。"""
    keys = ("residency", "cantonese", "mandarin", "graduation_year", "needs_sponsorship")
    return {k: p[k] for k in keys}


def describe(p: dict) -> str:
    return "　·　".join([
        T("HK permanent resident", "香港永久居民") if p["residency"] == "permanent"
        else T("Non-permanent resident", "非永久居民"),
        {"fluent": T("Fluent Cantonese", "粤语流利"), "limited": T("Basic Cantonese", "粤语基础"),
         "none": T("No Cantonese", "不会粤语")}[p["cantonese"]],
        T(f"Graduating {p['graduation_year']}", f"{p['graduation_year']} 年毕业"),
        T("Needs visa sponsorship", "需要签证担保") if p["needs_sponsorship"] else T("No sponsorship needed", "无需签证担保"),
    ])


# ---------------- 岗位 ----------------

def load_jobs() -> pd.DataFrame:
    if JOBS.exists():
        df = pd.read_csv(JOBS, dtype=str).fillna("")
    else:
        df = pd.DataFrame(columns=COLS)
    for c in COLS:
        if c not in df.columns:
            df[c] = ""
    df.loc[df["status"] == "", "status"] = STATUS_TODO
    return df[COLS]


def save_jobs(df: pd.DataFrame) -> None:
    demo.DATA.mkdir(exist_ok=True)
    df[COLS].to_csv(JOBS, index=False)


def _next_id(df: pd.DataFrame) -> str:
    nums = [int(i.split("-")[-1]) for i in df["id"] if i.split("-")[-1].isdigit()]
    return f"my-{(max(nums) + 1) if nums else 1:03d}"


def add_job(company: str, title: str, raw: str, deadline: str = "", url: str = "",
            keyword: str = "manual", added: dt.date | None = None) -> str:
    df = load_jobs()
    jid = _next_id(df)
    row = {c: "" for c in COLS}
    row.update({
        "id": jid, "keyword": keyword, "company": company.strip(), "title": title.strip(), "url": url.strip(),
        "raw_text": rules_mod.normalize(raw).strip(),  # 合并 PDF 断词，原文高亮才能对上
        "deadline": deadline.strip() or "not stated",
        "crawled_at": (added or dt.date.today()).isoformat(), "status": STATUS_TODO,
    })
    save_jobs(pd.concat([df, pd.DataFrame([row])], ignore_index=True))
    return jid


def update_job(jid: str, **fields) -> None:
    df = load_jobs()
    for k, v in fields.items():
        df.loc[df["id"] == jid, k] = v
    save_jobs(df)


def mark_applied(jid: str) -> None:
    update_job(jid, status=STATUS_APPLIED, applied_at=dt.date.today().isoformat())


def guess_title(raw: str) -> str:
    for line in raw.strip().splitlines():
        if line.strip():
            return demo.short(line.strip(), 80)
    return ""


# ---------------- 演示用示例岗位 ----------------

def load_samples(persona: dict, n_each: int = 3) -> int:
    """从仓库的真实 JobsDB 数据里挑一组示例：写明截止日的全部 + 每种结论各 n_each 个。

    录入日错开到最近一周，排期页看起来像真实使用了几天。
    """
    corpus = demo.load_corpus(include_mine=False)
    res = demo.analyze_frame(corpus, persona)
    corpus = corpus.merge(res[["uid", "verdict"]], on="uid")
    existing = set(load_jobs()["raw_text"])
    has_dl = corpus["deadline"].astype(str).str.match(r"\d{4}")
    picks = [corpus[has_dl]]
    for v in demo.VERDICTS:
        picks.append(corpus[(corpus["verdict"] == v) & ~has_dl].head(n_each))
    chosen = pd.concat(picks).drop_duplicates("uid")
    today = dt.date.today()
    added = 0
    for i, (_, r) in enumerate(chosen.iterrows()):
        if r["raw_text"] in existing:
            continue
        add_job("" if r["company"] in demo.NO_COMPANY_ALL else r["company"], r["title"], r["raw_text"],
                deadline=str(r["deadline"]).replace("not stated", ""), url=str(r.get("url", "")),
                keyword="sample", added=today - dt.timedelta(days=i % 6))
        added += 1
    return added


def clear_all() -> None:
    if JOBS.exists():
        JOBS.unlink()
