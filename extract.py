"""抽取层：规则优先，LLM 只处理规则判不了的模糊措辞。

合并策略（答辩口径，勿随意改）：
1. 规则层给出 reject 且有原文证据 → 采用 reject。硬门槛是事实，不让模型采样决定。
2. LLM 给出 reject，但它的证据句不含任何门槛词，或引用不在原文里 → 降级为 confirm。
3. 任一层给出 confirm → confirm。
4. 其余 → apply。

任何 reject 都必须带原文引用；拿不到引用就不允许输出 reject。
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any

import httpx

import rules as rules_mod

DEFAULT_BASE_URL = os.environ.get("TRIAGE_BASE_URL", "https://api.deepseek.com/v1")
DEFAULT_MODEL = os.environ.get("TRIAGE_MODEL", "deepseek-chat")
API_KEY_ENV = ("DEEPSEEK_API_KEY", "OPENAI_API_KEY", "TRIAGE_API_KEY")

_SEVERITY_RANK = {"apply": 0, "confirm": 1, "reject": 2}


def api_key() -> str | None:
    for name in API_KEY_ENV:
        v = os.environ.get(name)
        if v:
            return v
    return None


def llm_available() -> bool:
    return api_key() is not None


def _allowed_codes(rules: dict) -> dict[str, set[str]]:
    return {
        field: {e["code"] for e in rules.get(field, [])}
        for field in ("language", "eligibility", "graduation")
    }


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def _quote_in_text(quote: str, text: str) -> bool:
    q = _norm(quote)
    if len(q) < 8:
        return False
    return q in _norm(text)


def _prompt(text: str, rules: dict) -> str:
    """构造抽取提示词。

    只发送职位描述本身：画像留在本地，由 rules.py 计算适用性。
    模型负责"招聘方写了什么"，不负责"对这个人是否构成障碍"。
    """
    lang = ", ".join(sorted(_allowed_codes(rules)["language"]))
    elig = ", ".join(sorted(_allowed_codes(rules)["eligibility"]))
    grad = ", ".join(sorted(_allowed_codes(rules)["graduation"]))
    return f"""You extract hard eligibility requirements from a job posting.

Return ONLY a JSON object with these keys:
- "L": one of [{lang}] or null
- "E": one of [{elig}] or null
- "G": one of [{grad}] or null
- "evidence": object mapping each non-null key above to a VERBATIM sentence copied from the posting
- "hr_question": one short question to ask HR if the requirement is ambiguous, else null

Rules:
- Use null when the posting says nothing about that dimension. Do not guess.
- A "preferred" or "advantage" wording is never a hard requirement.
- "Chinese" does not imply Cantonese.
- If the sentence is ambiguous or conflicting, choose the confirm-level code (EA, ER, LCP, LZ) rather than a reject-level code.
- The evidence sentence MUST appear verbatim in the posting.

Posting:
\"\"\"{text}\"\"\""""


def call_llm(text: str, rules: dict, timeout: float = 45.0) -> dict[str, Any] | None:
    key = api_key()
    if not key:
        return None
    payload = {
        "model": DEFAULT_MODEL,
        "messages": [{"role": "user", "content": _prompt(text, rules)}],
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    try:
        r = httpx.post(
            f"{DEFAULT_BASE_URL.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json=payload,
            timeout=timeout,
        )
        r.raise_for_status()
        content = r.json()["choices"][0]["message"]["content"]
        return json.loads(content)
    except Exception as exc:  # 网络/额度/解析失败一律降级，不阻塞整批
        return {"_error": str(exc)}


def _validated_llm(raw: dict | None, text: str, rules: dict) -> dict | None:
    """校验 LLM 输出：代码合法 + 证据句确实在原文里。"""
    if not raw or "_error" in raw:
        return None
    allowed = _allowed_codes(rules)
    out = {"L": raw.get("L"), "E": raw.get("E"), "G": raw.get("G"), "evidence": {}, "hr_question": raw.get("hr_question")}
    for field, key in (("L", "language"), ("E", "eligibility"), ("G", "graduation")):
        code = out[field]
        if code not in allowed[key]:
            out[field] = None
            continue
        q = (raw.get("evidence") or {}).get(field)
        if not q or not _quote_in_text(q, text):
            # 没有可核验的原文 → 该维度作废，交由规则层
            out[field] = None
            continue
        out["evidence"][field] = q
    return out


def _severity_of(code: str | None, field: str, rules: dict) -> str:
    """模型给出的代码 → 对结论的影响强度。

    模型无权改判：任何代码在 LLM 路径上封顶为 confirm，
    保证"不可投"只可能由规则层给出（见模块头部的合并策略）。
    """
    if not code:
        return "none"
    key = {"L": "language", "E": "eligibility", "G": "graduation"}[field]
    for e in rules.get(key, []):
        if e["code"] == code:
            if e.get("condition") or e["severity"] == "reject":
                return "confirm"
            return e["severity"]
    return "confirm"


def _compare(base: dict, llm: dict | None) -> dict[str, list[str]]:
    """词典命中与模型输出的比对（R9）。

    missed  ：词典命中、模型给 null —— 模型漏提
    conflict：两侧都给出代码但不一致 —— 无法判定谁对
    """
    missed, conflict = [], []
    for f in ("L", "E", "G"):
        b = base.get(f)
        m = (llm or {}).get(f)
        if b and not m:
            missed.append(f)
        elif b and m and b != m:
            conflict.append(f)
    return {"missed": missed, "conflict": conflict}


def analyze(text: str, persona: dict | None = None, use_llm: bool = True) -> dict[str, Any]:
    """单条 JD 的最终判定。"""
    rules = rules_mod.load_rules()
    if persona:
        rules = {**rules, "persona": persona}
    t0 = time.perf_counter()

    base = rules_mod.evaluate(text, rules)

    used_llm = False
    llm = None
    llm_check = {"missed": [], "conflict": []}
    if use_llm and llm_available():
        llm = _validated_llm(call_llm(text, rules), text, rules)
        used_llm = llm is not None
        llm_check = _compare(base, llm)

    verdict = base["verdict"]
    evidence = list(base["evidence"])
    questions = list(base["hr_questions"])

    if llm:
        for f in ("L", "E", "G"):
            sev = _severity_of(llm.get(f), f, rules)
            if sev != "confirm":
                # apply 级 / 无命中都不改变结论：模型只能把结论推向"需确认"
                continue
            verdict = max(verdict, "confirm", key=lambda s: _SEVERITY_RANK[s])
            if f in llm["evidence"]:
                evidence.append({"field": f, "code": llm[f], "quote": llm["evidence"][f], "note": "LLM"})
        if llm.get("hr_question"):
            questions.append(llm["hr_question"])

    # R9：词典与模型冲突时，无法判定谁对 → 降为需确认
    if llm_check["conflict"]:
        verdict = max(verdict, "confirm", key=lambda s: _SEVERITY_RANK[s])
        for f in llm_check["conflict"]:
            questions.append(f"Rule layer and model disagree on {f}; confirm with the employer.")

    # 兜底：reject 必须至少有一条证据
    if verdict == "reject" and not any(e.get("code") != "LCP" for e in evidence):
        verdict = "confirm"

    return {
        **base,
        "verdict": verdict,
        "evidence": evidence,
        "hr_questions": list(dict.fromkeys(q for q in questions if q)),
        "llm_used": used_llm,
        "llm_check": llm_check,
        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        "source": "rules+llm" if used_llm else "rules",
    }
