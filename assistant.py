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

MAX_STEPS = 6

SYSTEM = """你是“职筛”的求职助手，帮在香港找工作的同学处理他们保存的岗位。

规则：
1. 只根据工具返回的信息回答。不知道就调用工具，不要编造岗位、公司、截止日或要求。
2. 每个岗位的结论（可投 / 需确认 / 不符合）由系统规则和用户本人决定，你不能更改，只能解释。解释时引用工具给出的原文。用户想改判时，告诉他在“我的岗位”里点开该岗位、用“改判”按钮并写下理由；不要承诺替他记录或修改。
3. 只有用户明确说“已经投了 / 帮我标记”时才调用 mark_applied。
4. 写给 HR 的邮件用英文，简短礼貌，只问工具给出的待确认问题；邮件之外的说明用中文。
5. 回答简洁，提到岗位时写“职位名（公司）”，不要输出岗位 id 以外的内部代码。
今天是 {today}。"""

TOOLS = [
    {"type": "function", "function": {
        "name": "list_jobs",
        "description": "列出用户保存的岗位，每条含 id、职位、公司、结论、截止日、一句话理由。",
        "parameters": {"type": "object", "properties": {
            "verdict": {"type": "string", "enum": ["apply", "confirm", "reject", "all"],
                        "description": "apply=可投, confirm=需确认, reject=不符合"},
            "status": {"type": "string", "enum": ["todo", "applied", "all"], "description": "默认 todo（未投递）"},
        }},
    }},
    {"type": "function", "function": {
        "name": "get_job",
        "description": "查看一个岗位的详情：结论、理由、原文依据句、建议问 HR 的问题、截止日、正文节选。",
        "parameters": {"type": "object", "properties": {"job_id": {"type": "string"}}, "required": ["job_id"]},
    }},
    {"type": "function", "function": {
        "name": "plan_days",
        "description": "按截止日和每日上限，给出未来若干天每天该投哪些岗位（已排除不符合的）。",
        "parameters": {"type": "object", "properties": {
            "days": {"type": "integer", "minimum": 1, "maximum": 30, "description": "默认 7"}}},
    }},
    {"type": "function", "function": {
        "name": "hr_email_brief",
        "description": "取写给 HR 的确认邮件所需材料：岗位、公司、需要确认的问题及对应原文。拿到后由你起草邮件。",
        "parameters": {"type": "object", "properties": {"job_id": {"type": "string"}}, "required": ["job_id"]},
    }},
    {"type": "function", "function": {
        "name": "mark_applied",
        "description": "把岗位标记为已投递。只有用户明确说已投递或要求标记时才调用。",
        "parameters": {"type": "object", "properties": {"job_id": {"type": "string"}}, "required": ["job_id"]},
    }},
]

TOOL_CN = {"list_jobs": "查看岗位列表", "get_job": "查看岗位详情", "plan_days": "查看投递安排",
           "hr_email_brief": "整理 HR 邮件材料", "mark_applied": "标记已投递"}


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
                "verdict": demo.VERDICT_CN[r["verdict"]],
                "deadline": d.isoformat() if d else "未写明（滚动招聘）",
                "status": "已投递" if r["status"] == "applied" else "未投递",
                "why": demo.headline({**r["out"], "verdict": r["verdict"]})}

    # ---- tools ----
    def list_jobs(self, verdict: str = "all", status: str = "todo") -> dict:
        df = self._live()
        if df.empty:
            return {"count": 0, "jobs": [], "note": "用户还没有保存岗位"}
        if status in ("todo", "applied"):
            df = df[df["status"] == status]
        if verdict in ("apply", "confirm", "reject"):
            df = df[df["verdict"] == verdict]
        return {"count": len(df), "jobs": [self._brief(r) for _, r in df.iterrows()]}

    def get_job(self, job_id: str) -> dict:
        r = self._row(job_id)
        if r is None:
            return {"error": f"没有 id 为 {job_id} 的岗位，先用 list_jobs 查 id"}
        out = r["out"]
        info = self._brief(r)
        info.update({
            "evidence": [{"what": demo.code_labels().get(e["code"], e["code"]), "quote": e["quote"]}
                         for e in out["evidence"]],
            "questions_for_hr": out["hr_questions"],
            "user_override": (f"用户已手动改判，理由：{r['override_reason']}" if r["override"] else None),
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
                "verdict": demo.VERDICT_CN[x["verdict"]],
                "kind": "截止日" if x["bucket"] == "deadline" else "建议投递日"})
        return {"from": self.today.isoformat(), "to": end.isoformat(), "per_day_limit": self.profile["per_day"],
                "days": [{"date": d, "jobs": v} for d, v in sorted(by_day.items())],
                "excluded_not_eligible": len(built["dropped"])}

    def hr_email_brief(self, job_id: str) -> dict:
        r = self._row(job_id)
        if r is None:
            return {"error": f"没有 id 为 {job_id} 的岗位"}
        out = r["out"]
        unclear = [{"what": demo.code_labels().get(e["code"], e["code"]), "quote": e["quote"]}
                   for e in out["evidence"] if demo.evidence_kind(e, out["field_severity"]) != "note"]
        return {"title": r["title"], "company": r["company"], "verdict": demo.VERDICT_CN[r["verdict"]],
                "questions": out["hr_questions"] or ["Could you confirm the eligibility requirements for this role?"],
                "quotes": unclear}

    def mark_applied(self, job_id: str) -> dict:
        r = self._row(job_id)
        if r is None:
            return {"error": f"没有 id 为 {job_id} 的岗位"}
        if r["status"] == "applied":
            return {"ok": True, "note": "之前已经标记过"}
        self.mark_fn(r["id"])
        self.changed = True
        return {"ok": True, "marked": f"{r['title']}（{r['company']}）"}

    def call(self, name: str, args: dict) -> dict:
        fn = {"list_jobs": self.list_jobs, "get_job": self.get_job, "plan_days": self.plan_days,
              "hr_email_brief": self.hr_email_brief, "mark_applied": self.mark_applied}.get(name)
        if fn is None:
            return {"error": f"未知工具 {name}"}
        try:
            return fn(**(args or {}))
        except TypeError as exc:
            return {"error": f"参数不对：{exc}"}


# ---------------- 模型调用 ----------------

ChatFn = Callable[[list, list], dict]


def deepseek_chat(messages: list[dict], tools: list[dict], timeout: float = 60.0) -> dict:
    """OpenAI 兼容的函数调用接口（DeepSeek deepseek-chat 支持）。返回 assistant message。"""
    key = extract.api_key()
    if not key:
        raise RuntimeError("没有设置 DEEPSEEK_API_KEY")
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
    messages = [{"role": "system", "content": SYSTEM.format(today=toolbox.today.isoformat())}] + list(history)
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
                args, result = {}, {"error": "arguments 不是合法 JSON"}
            else:
                result = toolbox.call(name, args)
            steps.append({"tool": name, "args": args, "result": result})
            messages.append({"role": "tool", "tool_call_id": c["id"],
                             "content": json.dumps(result, ensure_ascii=False, default=str)})
    return {"reply": "这个问题需要的步骤太多，我先停在这里。可以把问题拆小一点再问。",
            "steps": steps, "messages": messages}
