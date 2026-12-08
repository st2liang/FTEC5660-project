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
from typing import Any, Callable

import httpx

import rules as rules_mod
from i18n import T


def _load_dotenv(path=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")) -> None:
    """读取仓库根目录的 .env（已被 .gitignore 排除）。已有的环境变量优先，不覆盖。"""
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.removeprefix("export ").split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()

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


MAX_RETRIES = 2
FIELD_KEY = {"L": "language", "E": "eligibility", "G": "graduation"}
# 抽取轨迹（后台“抽取过程”页）的显示文字，跟随界面语言
_FIELD_NAME = {"L": ("language", "语言"), "E": ("eligibility", "身份/签证"), "G": ("graduation", "毕业年份")}
_VERDICT_NAME = {"apply": ("Apply", "可投"), "confirm": ("Check first", "需确认"), "reject": ("Not eligible", "不符合")}


def _f(field: str) -> str:
    return T(*_FIELD_NAME[field])


def _v(verdict: str) -> str:
    return T(*_VERDICT_NAME[verdict])

LLMFn = Callable[[list], dict]


def _chat_json(messages: list[dict], timeout: float = 45.0) -> dict[str, Any]:
    """一次 JSON 模式的对话调用。网络/额度/解析失败返回 {"_error": ...}，不抛异常。"""
    key = api_key()
    if not key:
        return {"_error": "no api key"}
    payload = {
        "model": DEFAULT_MODEL,
        "messages": messages,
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
    except Exception as exc:  # 网络/额度失败一律降级，不阻塞整批
        return {"_error": str(exc)}
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        return {"_bad_json": content}


def call_llm(text: str, rules: dict, timeout: float = 45.0) -> dict[str, Any] | None:
    """单次抽取（不带自我纠错），保留给旧调用方。"""
    if not api_key():
        return None
    return _chat_json([{"role": "user", "content": _prompt(text, rules)}], timeout)


def _check(raw: dict | None, text: str, rules: dict) -> tuple[dict | None, list[dict]]:
    """校验 LLM 输出：代码合法 + 证据句确实在原文里。

    返回 (通过校验的结果, 问题列表)。问题列表里每一项会作为反馈发回模型重试。
    """
    if not raw or "_error" in raw:
        return None, [{"field": None, "kind": "error", "msg": (raw or {}).get("_error", "no response")}]
    if "_bad_json" in raw:
        return None, [{"field": None, "kind": "json", "msg": "reply was not valid JSON"}]
    allowed = _allowed_codes(rules)
    out = {"L": None, "E": None, "G": None, "evidence": {}, "hr_question": raw.get("hr_question")}
    problems = []
    for field, key in FIELD_KEY.items():
        code = raw.get(field)
        if code in (None, "", "null"):
            continue
        if code not in allowed[key]:
            problems.append({"field": field, "kind": "code", "code": code,
                             "msg": f'"{field}": "{code}" is not one of the allowed codes '
                                    f'[{", ".join(sorted(allowed[key]))}]'})
            continue
        q = (raw.get("evidence") or {}).get(field)
        if not q:
            problems.append({"field": field, "kind": "quote", "code": code,
                             "msg": f'"{field}": "{code}" has no evidence sentence'})
            continue
        if not _quote_in_text(q, text):
            problems.append({"field": field, "kind": "quote", "code": code,
                             "msg": f'"{field}": the evidence "{q[:120]}" does not appear verbatim in the posting'})
            continue
        terms = (rules.get("llm_evidence_terms") or {}).get(code)
        if terms and not re.search(terms, q):
            problems.append({"field": field, "kind": "relevance", "code": code,
                             "msg": f'"{field}": the evidence "{q[:120]}" is in the posting but does not support '
                                    f'code {code} (it never mentions what {code} is about). Pick the code this sentence '
                                    f'actually supports, quote a sentence that supports {code}, or use null. '
                                    f'Remember: "Chinese" alone does not mean Cantonese.'})
            continue
        out[field] = code
        out["evidence"][field] = q
    return out, problems


def _validated_llm(raw: dict | None, text: str, rules: dict) -> dict | None:
    """兼容旧接口：只要通过校验的部分。"""
    return _check(raw, text, rules)[0]


def _feedback(problems: list[dict]) -> str:
    lines = "\n".join(f"- {p['msg']}" for p in problems)
    return ("Your previous answer failed verification:\n" + lines + "\n\n"
            "Fix these problems and return the complete JSON object again. "
            "Copy evidence sentences character for character from the posting. "
            "If you cannot find a sentence that supports a code, set that key to null.")


def _step(kind: str, title: str, detail: str = "", status: str = "ok") -> dict:
    return {"kind": kind, "title": title, "detail": detail, "status": status}


def llm_extract(text: str, rules: dict, llm_fn: LLMFn | None = None,
                max_retries: int = MAX_RETRIES) -> dict[str, Any]:
    """带自我纠错的抽取循环。

    抽取 → 校验（代码合法、引用逐字在原文中）→ 不通过则把具体错误发回模型重试，
    最多 max_retries 次。仍无法核验、且会影响结论的维度记为 unresolved，
    由 analyze() 降为“需确认”，不允许模型凭无法核验的判断改变结论。
    """
    fn = llm_fn or _chat_json
    messages = [{"role": "user", "content": _prompt(text, rules)}]
    trace: list[dict] = []
    kept: dict[str, Any] = {"L": None, "E": None, "G": None, "evidence": {}, "hr_question": None}
    problems: list[dict] = []
    attempts = 0
    for attempt in range(max_retries + 1):
        attempts = attempt + 1
        raw = fn(messages)
        if raw and "_error" in raw:
            trace.append(_step("llm", T(f"Call {attempts} failed", f"第 {attempts} 次调用失败"), raw["_error"][:200], "fail"))
            break
        claimed = {f: raw.get(f) for f in FIELD_KEY if raw and raw.get(f)} if raw and "_bad_json" not in raw else {}
        trace.append(_step("llm", T(f"Extraction attempt {attempts}", f"第 {attempts} 次抽取"),
                           T("Model proposed: ", "模型给出：")
                           + (", ".join(f"{f}={c}" for f, c in claimed.items()) or T("null for all three fields", "三个维度均为 null"))
                           if raw and "_bad_json" not in raw else T("The response was not valid JSON", "返回的不是合法 JSON")))
        out, problems = _check(raw, text, rules)
        if out:
            # 已经核验通过的维度保留下来，后续轮次只补不覆盖
            for f in FIELD_KEY:
                if out[f] and not kept[f]:
                    kept[f] = out[f]
                    kept["evidence"][f] = out["evidence"][f]
            kept["hr_question"] = out.get("hr_question") or kept["hr_question"]
        problems = [p for p in problems if not (p["field"] and kept[p["field"]])]
        ok_fields = [f for f in FIELD_KEY if kept[f]]
        if not problems:
            trace.append(_step("verify", T("Verification passed", "核验通过"),
                               (T("Verified: ", "已核验：") + T(", ", "、").join(f"{_f(f)} {kept[f]}" for f in ok_fields))
                               if ok_fields else T("No quotes to verify", "没有需要核验的引用")))
            break
        trace.append(_step("verify", T(f"Verification found {len(problems)} problem(s)", f"核验发现 {len(problems)} 个问题"),
                           "; ".join(p["msg"] for p in problems), "warn"))
        if attempt < max_retries:
            messages = messages + [
                {"role": "assistant", "content": json.dumps(raw, ensure_ascii=False)
                 if raw and "_bad_json" not in raw else str((raw or {}).get("_bad_json", ""))},
                {"role": "user", "content": _feedback(problems)},
            ]
            trace.append(_step("retry", T("Sent the errors back to the model to rewrite", "把错误发回模型，要求重写"),
                              T(f"Retry {attempt + 1}/{max_retries}", f"第 {attempt + 1}/{max_retries} 次重试"), "warn"))

    unresolved = []
    if problems and problems[0]["kind"] != "error":
        for p in problems:
            if p["field"] and p["kind"] in ("quote", "relevance") and _severity_of(p["code"], p["field"], rules) == "confirm":
                unresolved.append({"field": p["field"], "code": p["code"]})
        if unresolved:
            trace.append(_step("downgrade", T("Still unverified after retries", "重试后仍无法核验"),
                               T("These fields may hold a requirement but have no supporting quote; ask HR: ",
                                 "以下维度可能有门槛但拿不到原文，交给你问 HR：")
                               + T(", ", "、").join(f"{_f(u['field'])} {u['code']}" for u in unresolved), "warn"))
        elif problems:
            trace.append(_step("downgrade", T("Still unverified after retries", "重试后仍无法核验"),
                               T("These outputs do not affect the result and were dropped", "这些输出不影响结论，已丢弃"), "warn"))
    failed = bool(trace) and trace[0]["status"] == "fail" and not any(kept[f] for f in FIELD_KEY)
    return {"result": None if failed else kept, "unresolved": unresolved, "trace": trace, "attempts": attempts}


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


def _rules_steps(base: dict) -> list[dict]:
    steps = []
    if base.get("injection"):
        n_inj = len(base["injection"])
        steps.append(_step("guard", T(f"Removed {n_inj} line(s) that look like prompt injection", f"剔除 {n_inj} 行疑似提示注入"),
                           T("Not used for the decision and not sent to the model: ", "这些行不参与判定，也不发给模型：") + " | ".join(l[:80] for l in base["injection"]), "warn"))
    hits = [f"{f}={base[f]}" for f in ("L", "E", "G") if base.get(f)]
    detail = ((T("Matched: ", "命中：") + ", ".join(hits)) if hits else T("No requirement phrases matched", "没有命中任何门槛词")) \
        + T(f"; rule result: {_v(base['verdict'])}", f"；规则结论：{_v(base['verdict'])}")
    if base.get("contradictions"):
        detail += T("; contradiction → Check first: ", "；前后矛盾 → 需确认：") + ", ".join(base["contradictions"].values())
    steps.append(_step("rules", T("Rule scan", "规则层扫描"), detail))
    return steps


def analyze(text: str, persona: dict | None = None, use_llm: bool = True,
            llm_fn: LLMFn | None = None) -> dict[str, Any]:
    """单条 JD 的最终判定。

    llm_fn 可注入（测试或换模型用）；不注入时走 DeepSeek，没有 key 则纯规则。
    """
    rules = rules_mod.load_rules()
    if persona:
        rules = {**rules, "persona": persona}
    t0 = time.perf_counter()

    base = rules_mod.evaluate(text, rules)
    trace = _rules_steps(base)
    # 发给模型的正文与规则层看到的一致：合并 PDF 断词、去掉写给 AI 的指令行、去掉网申表单区
    clean, _ = rules_mod.strip_injection(rules_mod.normalize(text), rules)
    clean = rules_mod.strip_form_block(clean, rules)

    used_llm = False
    llm = None
    unresolved: list[dict] = []
    attempts = 0
    llm_check = {"missed": [], "conflict": []}
    if use_llm and (llm_fn or llm_available()):
        ext = llm_extract(clean, rules, llm_fn=llm_fn)
        trace += ext["trace"]
        llm, unresolved, attempts = ext["result"], ext["unresolved"], ext["attempts"]
        used_llm = llm is not None
        llm_check = _compare(base, llm) if llm is not None else llm_check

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

    # 自我纠错后仍无法核验、但可能构成门槛的维度 → 需确认，由用户问 HR
    for u in unresolved:
        if base.get(u["field"]):
            continue  # 规则层已有带原文的判断，以规则为准
        verdict = max(verdict, "confirm", key=lambda s: _SEVERITY_RANK[s])
        questions.append(f"Could you confirm whether there is any {FIELD_KEY[u['field']]} requirement for this role?")

    # R9：词典与模型冲突时，无法判定谁对 → 降为需确认
    if llm_check["conflict"]:
        verdict = max(verdict, "confirm", key=lambda s: _SEVERITY_RANK[s])
        for f in llm_check["conflict"]:
            questions.append(f"Rule layer and model disagree on {f}; confirm with the employer.")

    # 兜底：reject 必须至少有一条证据
    if verdict == "reject" and not any(e.get("code") != "LCP" for e in evidence):
        verdict = "confirm"

    if any(st["kind"] == "llm" for st in trace):
        notes = []
        if llm_check["conflict"]:
            where = T(", ", "、").join(_f(f) for f in llm_check["conflict"])
            if base["verdict"] == "reject":
                notes.append(T(f"Rules and model disagree on {where}; the rules have a quote, so the result stays "
                               "“Not eligible” with an HR question",
                               f"规则与模型在 {where} 上不一致；规则有原文证据，维持“不符合”，并附 HR 问题"))
            else:
                notes.append(T(f"Rules and model disagree on {where} → Check first", f"规则与模型在 {where} 上不一致 → 需确认"))
        if llm_check["missed"]:
            missed = T(", ", "、").join(_f(f) for f in llm_check["missed"])
            notes.append(T(f"The model missed {missed}; the rules stand", f"模型漏提 {missed}，以规则为准"))
        if verdict != base["verdict"]:
            a, b = _v(base["verdict"]), _v(verdict)
            notes.append(T(f"Result changed from “{a}” to “{b}”", f"结论由“{a}”调整为“{b}”"))
        trace.append(_step("merge", T("Merge rules and model", "合并规则与模型"),
                           T("; ", "；").join(notes) or T("The model did not change the rule result (it cannot mark a job "
                                                          "“Not eligible” on its own)",
                                                          "模型没有改变规则结论（模型无权单独给出“不符合”）"),
                           "warn" if verdict != base["verdict"] else "ok"))

    return {
        **base,
        "verdict": verdict,
        "evidence": evidence,
        "hr_questions": list(dict.fromkeys(q for q in questions if q)),
        "llm_used": used_llm,
        "llm_check": llm_check,
        "llm_attempts": attempts,
        "unresolved": unresolved,
        "trace": trace,
        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        "source": "rules+llm" if used_llm else "rules",
    }
