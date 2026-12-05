"""规则层：从 JD 正文里抽硬门槛，并与 persona 对照给出字段级判定。

设计原则（对应编码手册 v1.0）：
1. 只认"明确写出"的表达；模糊措辞归 confirm，不归 reject。
2. "preferred / advantage" 不升级为 required。
3. "Chinese" 不推断为粤语。
4. 否定句（"Cantonese is not required"）不产生约束，记 0。
5. 每条判定必须带原文引用句，否则不允许输出 reject。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

RULES_PATH = Path(__file__).with_name("rules.yaml")

# 严重程度排序：apply < confirm < reject
_SEVERITY_RANK = {"apply": 0, "confirm": 1, "reject": 2}

# 同严重度时的具体性排序（数值大者优先保留）
_SPECIFICITY = {
    "GY": 4, "GX": 4, "EP": 3, "EN": 3, "LC": 3,
    "LCP": 2, "GR": 2, "ER": 2, "EA": 2,
    "GF": 1, "LZ": 1, "LM": 1, "LE": 1, "EL": 1, "ES": 1,
}

# 每个代码对应的、可直接问 HR 的问题（离线兜底；LLM 可覆盖）
HR_QUESTIONS = {
    "LC": "Does this role require spoken Cantonese in daily work, or is Mandarin/English sufficient?",
    "LCP": "Is Cantonese a hard requirement or only an advantage for this role?",
    "LZ": "Does 'Chinese' here include Mandarin, or is spoken Cantonese expected?",
    "LM": "Is Mandarin required, and at what level?",
    "EP": "Is permanent residency a hard requirement, or will non-permanent residents be considered?",
    "ER": "Does the role accept a student visa holder, and what work authorisation is needed?",
    "ES": "Is visa sponsorship available for this role, and from which stage?",
    "EN": "Is sponsorship really unavailable, or is it decided case by case?",
    "EL": "How strongly is local-graduate preference applied in screening?",
    "EA": "What exactly counts as 'eligibility to work' for this posting?",
    "GY": "Is the graduating-year limit strict, or would a 2027 graduate be considered?",
    "GX": "Is the stated experience minimum strict for fresh graduates?",
}


def load_rules(path: str | Path = RULES_PATH) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.。;；!?！？\n])\s*", text)
    return [p.strip() for p in parts if p and p.strip()]


def _is_negated(text: str, start: int, end: int, window: int, markers: list[str]) -> bool:
    lo = max(0, start - window)
    hi = min(len(text), end + window)
    chunk = text[lo:hi].lower()
    return any(m.lower() in chunk for m in markers)


def _sentence_span(text: str, start: int, end: int) -> tuple[int, int]:
    left = max(
        text.rfind("。", 0, start),
        text.rfind(".", 0, start),
        text.rfind(";", 0, start),
        text.rfind("\n", 0, start),
    )
    right_candidates = [
        i for i in (text.find("。", end), text.find(".", end), text.find(";", end), text.find("\n", end)) if i != -1
    ]
    right = min(right_candidates) if right_candidates else len(text)
    return left + 1, right


def _quote_for(text: str, start: int, end: int) -> str:
    """返回包含命中位置的完整句子，用于证据展示。"""
    left, right = _sentence_span(text, start, end)
    quote = text[left:right].strip()
    return quote or text[max(0, start - 40): end + 40].strip()


def _preference_in_sentence(text: str, start: int, end: int, markers: list[str]) -> bool:
    """优先标记只在同一句内生效，避免被相邻句子的 'a plus' 误伤。"""
    left, right = _sentence_span(text, start, end)
    sentence = text[left:right].lower()
    return any(m.lower() in sentence for m in markers)


def _years_in(text: str) -> list[int]:
    return [int(y) for y in re.findall(r"\b((?:19|20)\d{2})\b", text)]


def strip_form_block(text: str, rules: dict) -> str:
    """剔除正文末尾的网申表单选项区。

    招聘页常把 "Which of the following statements best describes you" 之后的
    单选选项（"I am a Hong Kong permanent resident"）一起复制进来。这些是
    表单选项，不是招聘要求，若参与匹配会把可投岗位误判成需确认或不可投。
    """
    for pat in rules.get("form_block_markers", []):
        m = re.search(pat, text)
        if m:
            return text[: m.start()].rstrip()
    return text


def _condition_holds(condition: str | None, persona: dict[str, Any], matched_years: list[int]) -> bool:
    if not condition:
        return True
    if condition == "cantonese_limited":
        return persona.get("cantonese") != "fluent"
    if condition == "non_permanent":
        return persona.get("residency") != "permanent"
    if condition == "needs_sponsorship":
        return bool(persona.get("needs_sponsorship"))
    if condition == "grad_year_mismatch":
        year = int(persona.get("graduation_year", 0))
        # 抽不到年份时不得判 reject，交由上层降级为 confirm
        return bool(matched_years) and year not in matched_years
    raise ValueError(f"unknown condition: {condition}")


def _scan_group(text: str, entries: list[dict], rules: dict) -> list[dict]:
    """在一个类别（language / eligibility / graduation）内扫描所有模式。"""
    window = int(rules.get("negation_window", 24))
    markers = rules.get("negation_markers", [])
    pref_window = int(rules.get("preference_window", 30))
    pref_markers = rules.get("preference_markers", [])
    exempt_markers = rules.get("exemption_markers", [])
    multi_markers = rules.get("multilingual_markers", [])
    hits: list[dict] = []
    for entry in entries:
        for pat in entry["patterns"]:
            for m in re.finditer(pat, text):
                if _is_negated(text, m.start(), m.end(), window, markers):
                    continue
                # "fluent Cantonese ... is a strong plus" / "PR preferred" 属优先，不是硬门槛
                if entry.get("downgrade_if_preferred") and _preference_in_sentence(
                    text, m.start(), m.end(), pref_markers
                ):
                    continue
                # "2 years of experience, fresh graduate will also be considered"
                # 经验门槛被明确豁免，不再构成本人的障碍
                if entry.get("downgrade_if_exempt") and _preference_in_sentence(
                    text, m.start(), m.end(), exempt_markers
                ):
                    continue
                # 必须性语境：GF 只在"required / must / only"等明确限定下成立
                if entry.get("require_marker") and not _preference_in_sentence(
                    text, m.start(), m.end(), rules.get("required_markers", [])
                ):
                    continue
                matched_years = _years_in(m.group(0))
                holds = _condition_holds(entry.get("condition"), rules["persona"], matched_years)
                severity = entry["severity"]
                # 条件不成立（例如 persona 粤语流利）→ 该门槛对本人不构成障碍
                if not holds:
                    severity = "apply"
                # 抽不到年份的 GY：降级为 confirm
                if entry.get("condition") == "grad_year_mismatch" and not matched_years:
                    severity = "confirm"
                # 多语并列（"bilingual fluency" / "Cantonese, English and Mandarin"）时
                # 无法确定粤语是否硬性要求 → 降为需确认，不判不可投
                if severity == "reject" and entry.get("confirm_if_multilingual") and _preference_in_sentence(
                    text, m.start(), m.end(), multi_markers
                ):
                    severity = "confirm"
                hits.append(
                    {
                        "code": entry["code"],
                        "label": entry["label"],
                        "severity": severity,
                        "quote": _quote_for(text, m.start(), m.end()),
                        "years": matched_years,
                    }
                )
                break  # 同一入口命中一次即可，避免重复证据
    return hits


def _pick(hits: list[dict]) -> dict | None:
    """同一类别内取最严重的一条；同严重度时取更具体的代码。

    tie-break 例：同时命中 GF（应届）与 GY（限 2027 届）时保留 GY，
    因为限定届别比"欢迎应届"更具体、信息量更大。
    """
    if not hits:
        return None
    return max(hits, key=lambda h: (_SEVERITY_RANK[h["severity"]], _SPECIFICITY.get(h["code"], 0)))


def deadline_is_stated(text: str, rules: dict) -> bool:
    window = int(rules.get("negation_window", 24))
    markers = rules.get("negation_markers", [])
    for pat in rules.get("deadline_hint", {}).get("patterns", []):
        for m in re.finditer(pat, text):
            if not _is_negated(text, m.start(), m.end(), window, markers):
                return True
    return False


def evaluate(text: str, rules: dict | None = None) -> dict[str, Any]:
    """对单条 JD 做规则判定。

    返回：
      L / E / G: 命中的代码或 None
      field_severity: {L: apply|confirm|reject|none, ...}
      verdict: apply | confirm | reject
      evidence: 决定性字段的原文引用
      hr_questions: 需要向 HR 确认的问题
      reasons: 人类可读的理由
    """
    rules = rules or load_rules()
    text = (text or "").replace("\u00a0", " ")
    # 先剔除网申表单选项区，避免 "I am a permanent resident" 这类选项被当成要求
    text = strip_form_block(text, rules)

    lang_hits = _scan_group(text, rules.get("language", []), rules)
    elig_hits = _scan_group(text, rules.get("eligibility", []), rules)
    grad_hits = _scan_group(text, rules.get("graduation", []), rules)

    picked = {"L": _pick(lang_hits), "E": _pick(elig_hits), "G": _pick(grad_hits)}
    field_severity = {
        k: (v["severity"] if v else "none") for k, v in picked.items()
    }
    verdict = max(field_severity.values(), key=lambda s: _SEVERITY_RANK.get(s, -1))
    # 三个维度都没命中 = 未发现硬门槛，应判可投，不能留成 "none"
    if verdict == "none":
        verdict = "apply"

    evidence, reasons, questions = [], [], []
    for field, hit in picked.items():
        if not hit or hit["severity"] == "apply":
            continue
        evidence.append({"field": field, "code": hit["code"], "quote": hit["quote"]})
        reasons.append(f"{field}:{hit['code']} — {hit['label']}")
    # apply 级别但值得提示的（粤语优先、仅要求中文）也给证据，便于人工复核
    for field, hit in picked.items():
        if hit and hit["severity"] == "apply" and hit["code"] in {"LCP", "LZ", "EL", "GR", "GF"}:
            evidence.append({"field": field, "code": hit["code"], "quote": hit["quote"], "note": hit["label"]})

    for field, hit in picked.items():
        if not hit:
            continue
        if field_severity[field] == "confirm" or hit["code"] in {"LCP", "LZ", "ER", "EA"}:
            q = HR_QUESTIONS.get(hit["code"])
            if q:
                questions.append(q)

    return {
        "L": picked["L"]["code"] if picked["L"] else None,
        "E": picked["E"]["code"] if picked["E"] else None,
        "G": picked["G"]["code"] if picked["G"] else None,
        "field_severity": field_severity,
        "verdict": verdict,
        "evidence": evidence,
        "hr_questions": questions,
        "reasons": reasons,
        "deadline_stated": deadline_is_stated(text, rules),
        "source": "rules",
    }
