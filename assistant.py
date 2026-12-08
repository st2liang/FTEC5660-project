"""问职筛：一个会调用工具的对话助手。

模型不直接看数据库，只能通过下面几个工具拿信息、做操作：
  list_jobs       列出我的岗位（可按结论 / 状态筛选）
  get_job         看某个岗位的结论、原文依据、HR 问题
  plan_days       未来几天的投递安排
  hr_email_brief  写给 HR 的邮件所需材料（岗位、要确认的问题、原文）
  mark_applied    把岗位标记为已投递（只在用户明确要求时调用）

边界（写在系统提示里，也在代码里兜底）：
  - 结论只能来自规则层 + 用户改判，助手不能改判；
  - 画像不发给模型，工具只返回“对你是否构成障碍”的结论和原文；
  - 每轮最多 MAX_STEPS 次模型调用，防止循环。
"""
from __future__ import annotations

import datetime as dt
import json
from typing import Any, Callable

import httpx
import pandas as pd

import demo
import extract
import plan as plan_mod
from i18n import lang

MAX_STEPS = 6

SYSTEM = """You are the JobSieve assistant. You help students looking for jobs in Hong Kong work with the jobs they have saved.

Rules:
1. Answer only from what the tools return. If you do not know, call a tool. Never invent jobs, companies, deadlines or requirements.
2. Each job's result (Apply / Check first / Not eligible) is set by the system rules and by the user. You cannot change it; you can only explain it, quoting the evidence the tools return. If the user wants to change a result, tell them to open the job in "My jobs", press "Override" and record a reason. Do not promise to record or change it yourself.
3. Call mark_applied only when the user clearly says they have applied or asks you to mark a job.
4. Emails to HR are short and polite, and ask only the open questions the tools return.
5. {reply_rule} Keep it short. Refer to a job as "Title (Company)". Do not show internal codes other than job ids.
Today is {today}."""

# 回答语言跟随界面；工具数据固定英文，HR 邮件固定英文
REPLY_RULE = {
    "en": "Reply in English.",
    "zh": ("Reply in Simplified Chinese, but write emails to HR in English. In the interface the results are called "
           "可投 (Apply), 需确认 (Check first) and 不符合 (Not eligible); the pages are 我的岗位 (My jobs) and the button "
           "is 改判 (Override). Use these Chinese names."),
}

TOOLS = [
    {"type": "function", "function": {
        "name": "list_jobs",
        "description": "List the jobs the user has saved: id, title, company, result, deadline and a one-line reason.",
        "parameters": {"type": "object", "properties": {
            "verdict": {"type": "string", "enum": ["apply", "confirm", "reject", "all"],
                        "description": "apply=Apply, confirm=Check first, reject=Not eligible"},
            "status": {"type": "string", "enum": ["todo", "applied", "all"], "description": "Default todo (not yet applied)"},
        }},
    }},
    {"type": "function", "function": {
        "name": "get_job",
        "description": "Details of one job: result, reason, evidence quotes, suggested HR questions, deadline and an excerpt.",
        "parameters": {"type": "object", "properties": {"job_id": {"type": "string"}}, "required": ["job_id"]},
    }},
    {"type": "function", "function": {
        "name": "plan_days",
        "description": "Which jobs to apply for on each of the next few days, by deadline and daily limit (Not eligible jobs excluded).",
        "parameters": {"type": "object", "properties": {
            "days": {"type": "integer", "minimum": 1, "maximum": 30, "description": "Default 7"}}},
    }},
    {"type": "function", "function": {
        "name": "hr_email_brief",
        "description": "Material for an email to HR: job, company, the open questions and the quotes behind them. You draft the email from it.",
        "parameters": {"type": "object", "properties": {"job_id": {"type": "string"}}, "required": ["job_id"]},
    }},
    {"type": "function", "function": {
        "name": "mark_applied",
        "description": "Mark a job as applied. Call only when the user says they applied or asks you to mark it.",
        "parameters": {"type": "object", "properties": {"job_id": {"type": "string"}}, "required": ["job_id"]},
    }},
]

# 对话框里“调用了哪些工具”的显示名（英文, 中文）
TOOL_NAME = {"list_jobs": ("Listed jobs", "查看岗位列表"), "get_job": ("Read job details", "查看岗位详情"),
             "plan_days": ("Checked the schedule", "查看投递安排"), "hr_email_brief": ("Gathered HR email material", "整理 HR 邮件材料"),
             "mark_applied": ("Marked as applied", "标记已投递")}


class Toolbox:
    """工具的实际实现。jobs 是 ui.my_jobs() 的结果（含 out / verdict 列）。"""

    def __init__(self, jobs: pd.DataFrame, profile: dict, mark_fn: Callable[[str], None],
                 today: dt.date | None = None):
        self.jobs = jobs
        self.profile = profile
        self.mark_fn = mark_fn
        self.today = today or dt.date.today()
        self.changed = False

    def _live(self) -> pd.DataFrame:
        if self.jobs.empty:
            return self.jobs
        return self.jobs[self.jobs["status"] != "removed"]

    def _row(self, job_id: str):
        live = self._live()
        hit = live[live["id"] == str(job_id).strip()]
        return None if hit.empty else hit.iloc[0]

    @staticmethod
    def _brief(r) -> dict:
        d = plan_mod.parse_deadline(r["deadline"])
        return {"id": r["id"], "title": r["title"], "company": r["company"],
                "verdict": demo.VERDICT_NAME["en"][r["verdict"]],
                "deadline": d.isoformat() if d else "not stated (rolling)",
                "status": "applied" if r["status"] == "applied" else "not applied",
                "why": demo.headline({**r["out"], "verdict": r["verdict"]})}

    # ---- tools ----
    def list_jobs(self, verdict: str = "all", status: str = "todo") -> dict:
        df = self._live()
        if df.empty:
            return {"count": 0, "jobs": [], "note": "The user has not saved any jobs yet"}
        if status in ("todo", "applied"):
            df = df[df["status"] == status]
        if verdict in ("apply", "confirm", "reject"):
            df = df[df["verdict"] == verdict]
        return {"count": len(df), "jobs": [self._brief(r) for _, r in df.iterrows()]}

    def get_job(self, job_id: str) -> dict:
        r = self._row(job_id)
        if r is None:
            return {"error": f"No job with id {job_id}; call list_jobs to find ids"}
        out = r["out"]
        info = self._brief(r)
        info.update({
            "evidence": [{"what": demo._code_labels("en").get(e["code"], e["code"]), "quote": e["quote"]}
                         for e in out["evidence"]],
            "questions_for_hr": out["hr_questions"],
            "user_override": (f"Overridden by the user. Reason: {r['override_reason']}" if r["override"] else None),
            "text_excerpt": demo.short(r["raw_text"], 1500),
        })
        return info

    def plan_days(self, days: int = 7) -> dict:
        days = max(1, min(int(days or 7), 30))
        df = self._live()
        if df.empty:
            return {"days": []}
        todo = df[df["status"] == "todo"]
        rows = todo[["id", "company", "title", "verdict", "deadline", "crawled_at"]].to_dict("records")
        built = plan_mod.build_plan(rows, today=self.today, rolling_days=int(self.profile["rolling_days"]),
                                    per_day=int(self.profile["per_day"]))
        end = self.today + dt.timedelta(days=days - 1)
        by_day: dict[str, list] = {}
        for x in built["scheduled"]:
            if x["expired"] or x["due"] > end:
                continue
            by_day.setdefault(x["due"].isoformat(), []).append({
                "id": x["id"], "title": x["title"], "company": x["company"],
                "verdict": demo.VERDICT_NAME["en"][x["verdict"]],
                "kind": "deadline" if x["bucket"] == "deadline" else "suggested date"})
        return {"from": self.today.isoformat(), "to": end.isoformat(), "per_day_limit": self.profile["per_day"],
                "days": [{"date": d, "jobs": v} for d, v in sorted(by_day.items())],
                "excluded_not_eligible": len(built["dropped"])}

    def hr_email_brief(self, job_id: str) -> dict:
        r = self._row(job_id)
        if r is None:
            return {"error": f"No job with id {job_id}"}
        out = r["out"]
        unclear = [{"what": demo._code_labels("en").get(e["code"], e["code"]), "quote": e["quote"]}
                   for e in out["evidence"] if demo.evidence_kind(e, out["field_severity"]) != "note"]
        return {"title": r["title"], "company": r["company"], "verdict": demo.VERDICT_NAME["en"][r["verdict"]],
                "questions": out["hr_questions"] or ["Could you confirm the eligibility requirements for this role?"],
                "quotes": unclear}

    def mark_applied(self, job_id: str) -> dict:
        r = self._row(job_id)
        if r is None:
            return {"error": f"No job with id {job_id}"}
        if r["status"] == "applied":
            return {"ok": True, "note": "Already marked before"}
        self.mark_fn(r["id"])
        self.changed = True
        return {"ok": True, "marked": f"{r['title']}（{r['company']}）"}

    def call(self, name: str, args: dict) -> dict:
        fn = {"list_jobs": self.list_jobs, "get_job": self.get_job, "plan_days": self.plan_days,
              "hr_email_brief": self.hr_email_brief, "mark_applied": self.mark_applied}.get(name)
        if fn is None:
            return {"error": f"Unknown tool {name}"}
        try:
            return fn(**(args or {}))
        except TypeError as exc:
            return {"error": f"Bad arguments: {exc}"}


# ---------------- 模型调用 ----------------

ChatFn = Callable[[list, list], dict]


def deepseek_chat(messages: list[dict], tools: list[dict], timeout: float = 60.0) -> dict:
    """OpenAI 兼容的函数调用接口（DeepSeek deepseek-chat 支持）。返回 assistant message。"""
    key = extract.api_key()
    if not key:
        raise RuntimeError("DEEPSEEK_API_KEY is not set")
    r = httpx.post(
        f"{extract.DEFAULT_BASE_URL.rstrip('/')}/chat/completions",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json={"model": extract.DEFAULT_MODEL, "messages": messages, "tools": tools, "temperature": 0.3},
        timeout=timeout,
    )
    r.raise_for_status()
    return r.json()["choices"][0]["message"]


def run(history: list[dict], toolbox: Toolbox, chat_fn: ChatFn | None = None,
        max_steps: int = MAX_STEPS) -> dict[str, Any]:
    """跑一轮对话：模型 ⇄ 工具，直到模型给出文字回答或达到步数上限。

    history：此前的 user / assistant 文本消息。
    返回 {"reply": 最终回答, "steps": [{tool, args, result}], "messages": 本轮完整对话}
    """
    chat = chat_fn or deepseek_chat
    messages = [{"role": "system", "content": SYSTEM.format(today=toolbox.today.isoformat(), reply_rule=REPLY_RULE[lang()])}] + list(history)
    steps: list[dict] = []
    for _ in range(max_steps):
        msg = chat(messages, TOOLS)
        calls = msg.get("tool_calls") or []
        if not calls:
            return {"reply": msg.get("content") or "", "steps": steps, "messages": messages + [msg]}
        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
        for c in calls:
            name = c["function"]["name"]
            try:
                args = json.loads(c["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args, result = {}, {"error": "arguments are not valid JSON"}
            else:
                result = toolbox.call(name, args)
            steps.append({"tool": name, "args": args, "result": result})
            messages.append({"role": "tool", "tool_call_id": c["id"],
                             "content": json.dumps(result, ensure_ascii=False, default=str)})
    return {"reply": "This needs too many steps, so I stopped here. Try asking in smaller pieces.",
            "steps": steps, "messages": messages}
