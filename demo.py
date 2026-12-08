"""演示层的数据与展示辅助：样例语料、画像预设、证据高亮。

不含判定逻辑——判定全部走 extract.analyze / rules.evaluate，
这里只负责把结果变成界面上看得懂的东西。
"""
from __future__ import annotations

import functools
import html
import re
from pathlib import Path

import pandas as pd

import extract
import rules as rules_mod
from i18n import T, lang

ROOT = Path(__file__).parent
DATA = ROOT / "data"
USER_JOBS = DATA / "jobs.csv"

DATASETS = {
    "analysis30": ("Analysis set (analysis30)", "分析集 analysis30"),
    "final10": ("Final check (final10)", "检查集 final10"),
    "dev10": ("Dev set (dev10)", "开发集 dev10"),
}
MINE = "mine"


def dataset_label(key: str) -> str:
    return T(*DATASETS.get(key, ("Added by me", "我录入的")))

VERDICTS = ["apply", "confirm", "reject"]
VERDICT_NAME = {
    "en": {"apply": "Apply", "confirm": "Check first", "reject": "Not eligible"},
    "zh": {"apply": "可投", "confirm": "需确认", "reject": "不符合"},
}


def vname(v: str) -> str:
    """结论在当前界面语言下的名字。给模型看的工具输出固定用 VERDICT_NAME["en"]。"""
    return VERDICT_NAME[lang()][v]
VERDICT_ICON = {"apply": "✓", "confirm": "?", "reject": "✕"}
# 状态色（固定，不随主题变）：good / warning / critical，始终配图标和文字
VERDICT_COLOR = {"apply": "#0aac23", "confirm": "#fbb315", "reject": "#dc3c3d"}
VERDICT_TINT = {
    "apply": "rgba(10,172,35,0.12)",
    "confirm": "rgba(251,179,21,0.24)",
    "reject": "rgba(220,60,61,0.15)",
}
NOTE_TINT = "rgba(37,125,224,0.12)"
NOTE_COLOR = "#257de0"

FIELD_NAME = {"L": ("Language", "语言"), "E": ("Work eligibility", "身份/工作资格"), "G": ("Graduation / experience", "毕业年份/经验")}


def fname(f: str) -> str:
    return T(*FIELD_NAME[f])

DEFAULT_PERSONA = "Mainland master's student (default)"
PERSONA_ZH = {DEFAULT_PERSONA: "内地硕士（默认）", "Fluent Cantonese": "粤语流利",
              "HK permanent resident": "香港永久居民", "Graduated in 2026": "2026 届已毕业"}
NO_COMPANY_ALL = ("(company not stated)", "（未写公司）")


def persona_name(key: str) -> str:
    return T(key, PERSONA_ZH.get(key, key))


def no_company() -> str:
    return T(*NO_COMPANY_ALL)

# 画像预设：与计划书 5.1 的虚拟画像对应，每个只改一个变量，便于看清是哪个条件起作用
PERSONAS: dict[str, dict] = {
    DEFAULT_PERSONA: {
        "residency": "non_permanent", "cantonese": "limited", "mandarin": "fluent",
        "graduation_year": 2027, "needs_sponsorship": True,
    },
    "Fluent Cantonese": {
        "residency": "non_permanent", "cantonese": "fluent", "mandarin": "fluent",
        "graduation_year": 2027, "needs_sponsorship": True,
    },
    "HK permanent resident": {
        "residency": "permanent", "cantonese": "limited", "mandarin": "fluent",
        "graduation_year": 2027, "needs_sponsorship": False,
    },
    "Graduated in 2026": {
        "residency": "non_permanent", "cantonese": "limited", "mandarin": "fluent",
        "graduation_year": 2026, "needs_sponsorship": True,
    },
}


@functools.lru_cache(maxsize=4)
def _code_labels(lg: str) -> dict[str, str]:
    R = rules_mod.load_rules()
    out = {}
    for group in ("language", "eligibility", "graduation"):
        for e in R.get(group, []):
            out[e["code"]] = e.get("label_zh", e["label"]) if lg == "zh" else e["label"]
    return out


def code_labels() -> dict[str, str]:
    """代码 → 当前界面语言下的条件名（rules.yaml 的 label / label_zh）。"""
    return _code_labels(lang())


def _clean(v) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    return str(v).strip()


def load_corpus(include_mine: bool = True) -> pd.DataFrame:
    """三组规范数据 + 用户录入，统一成一张表。

    各数据集的 id 会重复（都从 job-001 起），界面里用 uid = 数据集/id 区分。
    """
    frames = []
    for ds in DATASETS:
        jobs = pd.read_csv(DATA / f"jobs.{ds}.csv").fillna("")
        labels = pd.read_csv(DATA / f"labels.{ds}.csv").fillna("")
        labels = labels[[c for c in labels.columns if c in {"id", "L_code", "E_code", "G_code"}]]
        df = jobs.merge(labels, on="id", how="left")
        df["dataset"] = ds
        frames.append(df)
    if include_mine and USER_JOBS.exists():
        mine = pd.read_csv(USER_JOBS).fillna("")
        if len(mine):
            mine["dataset"] = MINE
            frames.append(mine)
    df = pd.concat(frames, ignore_index=True).fillna("")
    df["uid"] = df["dataset"] + "/" + df["id"].astype(str)
    df["company"] = df["company"].map(_clean).replace("", no_company())
    df["title"] = df["title"].map(_clean)
    df["label"] = df.apply(lambda r: f"{short(r['company'], 22)} · {short(r['title'], 34)}", axis=1)
    return df


def short(s: str, n: int) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def analyze_frame(df: pd.DataFrame, persona: dict, use_llm: bool = False) -> pd.DataFrame:
    rows = []
    for _, r in df.iterrows():
        out = extract.analyze(str(r["raw_text"]), persona=persona, use_llm=use_llm)
        rows.append({
            "uid": r["uid"],
            "verdict": out["verdict"],
            "L": out["L"] or "", "E": out["E"] or "", "G": out["G"] or "",
            "reasons": out["reasons"],
            "field_severity": out["field_severity"],
            "hr_questions": out["hr_questions"],
            "evidence": out["evidence"],
            "deadline_stated": out["deadline_stated"],
            "source": out["source"],
        })
    return pd.DataFrame(rows)


# ---------------- 证据高亮 ----------------

def _find(text: str, quote: str) -> tuple[int, int] | None:
    q = (quote or "").strip()
    if not q:
        return None
    i = text.find(q)
    if i >= 0:
        return i, i + len(q)
    # 容忍空白差异
    pat = r"\s+".join(re.escape(p) for p in q.split())
    m = re.search(pat, text)
    return (m.start(), m.end()) if m else None


def evidence_kind(ev: dict, field_severity: dict) -> str:
    if ev.get("note") == "LLM":
        return "confirm"
    if ev.get("note"):
        return "note"
    sev = field_severity.get(ev["field"], "none")
    return sev if sev in {"confirm", "reject"} else "note"


def highlight_html(text: str, out: dict, labels: dict[str, str]) -> str:
    """把判定依据句在原文中标出来；网申表单区灰显并注明已剔除。"""
    text = rules_mod.normalize(text)
    R = rules_mod.load_rules()
    body = rules_mod.strip_form_block(text, R)
    cut = len(body)

    spans = []
    for line in rules_mod.strip_injection(text[:cut], R)[1]:
        pos = text.find(line)
        if pos >= 0 and line:
            spans.append((pos, pos + len(line), "injection", {}))
    for ev in out.get("evidence", []):
        pos = _find(text[:cut], ev.get("quote", ""))
        if pos:
            spans.append((pos[0], pos[1], evidence_kind(ev, out.get("field_severity", {})), ev))
    spans.sort(key=lambda s: (s[0], -s[1]))

    parts, i = [], 0
    for start, end, kind, ev in spans:
        if start < i:
            continue  # 重叠的证据只标第一条
        parts.append(_esc(text[i:start]))
        if kind == "injection":
            parts.append('<span style="color:#8a8a8a;text-decoration:line-through" '
                         f'title="{T("Looks like an instruction to AI tools; ignored", "疑似写给 AI 的指令，已忽略")}">' + _esc(text[start:end]) + '</span>'
                         '<sup style="font-size:0.72em;font-weight:600;margin-left:3px;color:#191919;'
                         'border:1px dashed #8a8a8a;border-radius:4px;padding:0 4px;white-space:nowrap">'
                         + T("Instruction to AI tools, ignored", "疑似写给 AI 的指令，已忽略") + '</sup>')
            i = end
            continue
        color = NOTE_COLOR if kind == "note" else VERDICT_COLOR[kind]
        tint = NOTE_TINT if kind == "note" else VERDICT_TINT[kind]
        tag = f"{ev['field']}·{ev['code']} {labels.get(ev['code'], '')}".strip()
        parts.append(
            f'<mark style="background:{tint};border-bottom:2px solid {color};'
            f'padding:1px 2px;border-radius:3px;color:inherit">{_esc(text[start:end])}'
            f'<sup style="font-size:0.72em;font-weight:600;margin-left:3px;'
            f'color:#191919;background:#fff;border:1px solid {color};border-radius:4px;'
            f'padding:0 4px;white-space:nowrap">{html.escape(tag)}</sup></mark>'
        )
        i = end
    parts.append(_esc(text[i:cut]))
    if cut < len(text):
        parts.append(
            '<div style="margin-top:10px;padding:8px 10px;border:1px dashed #b3b3b3;'
            'border-radius:6px;color:#8a8a8a">'
            '<div style="font-size:0.8em;font-weight:600;margin-bottom:4px">'
            + T("Application form options below: removed, not used for the decision", "以下为网申表单选项区，已剔除，不参与判定") + '</div>'
            f'{_esc(text[cut:])}</div>'
        )
    return (
        '<div style="line-height:1.75;font-size:0.92rem;max-height:520px;overflow:auto;'
        'padding:12px 14px;border:1px solid rgba(128,128,128,0.25);border-radius:8px">'
        + "".join(parts) + "</div>"
    )


def _esc(s: str) -> str:
    return html.escape(s).replace("\n", "<br>")


def headline(out: dict) -> str:
    """一句话结论，给卡片和详情页用。"""
    v = out["verdict"]
    if v == "reject" and out["reasons"]:
        codes = [out[f] for f in ("L", "E", "G") if out["field_severity"].get(f) == "reject" and out.get(f)]
        r = code_labels().get(codes[0], codes[0]) if codes else out["reasons"][0].split("—", 1)[-1].strip()
        return T(f"Does not fit your profile: {r}", f"不符合你的条件：{r}")
    if v == "confirm":
        codes = [out[f] for f in ("L", "E", "G") if out["field_severity"].get(f) == "confirm"]
        codes += [e["code"] for e in out.get("evidence", []) if e.get("note") == "LLM"]
        codes += [u["code"] for u in out.get("unresolved", [])]
        codes = list(dict.fromkeys(codes))
        what = T(", ", "、").join(code_labels().get(c, c) for c in codes) or T("some conditions", "部分条件")
        return T(f"Check with HR first: {what}", f"有条件写得不清楚（{what}），建议先问 HR")
    return T("No hard requirement found that blocks you", "没有发现对你构成障碍的硬性条件")


def verdict_badge(verdict: str, size: str = "1rem") -> str:
    c = VERDICT_COLOR[verdict]
    return (
        f'<span style="display:inline-flex;align-items:center;gap:6px;padding:3px 12px 3px 4px;'
        f'border-radius:999px;background:{VERDICT_TINT[verdict]};font-weight:650;font-size:{size};'
        f'color:#191919;line-height:1.4;white-space:nowrap">'
        f'<span style="display:inline-flex;align-items:center;justify-content:center;width:1.35em;height:1.35em;'
        f'border-radius:50%;background:{c};color:#fff;font-size:0.78em;font-weight:800">{VERDICT_ICON[verdict]}</span>'
        f'{vname(verdict)}</span>'
    )


def chip(code: str, labels: dict[str, str]) -> str:
    return (
        '<span style="display:inline-block;margin:2px 4px 2px 0;padding:0 6px;border-radius:4px;'
        'border:1px solid rgba(128,128,128,0.45);font-size:0.78rem">'
        f'{html.escape(code)} {html.escape(labels.get(code, ""))}</span>'
    )
