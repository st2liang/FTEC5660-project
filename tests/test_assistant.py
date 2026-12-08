"""问职筛助手：用脚本化的假模型测工具调用循环，不联网。"""
import datetime as dt
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import assistant  # noqa: E402
import demo  # noqa: E402
import extract  # noqa: E402

TODAY = dt.date(2026, 12, 7)
PROFILE = {**demo.PERSONAS[demo.DEFAULT_PERSONA], "rolling_days": 14, "per_day": 3}
POSTS = [
    ("my-001", "Data Analyst", "Acme", "Data Analyst\nPython and SQL. English is our working language.", "2026-12-20"),
    ("my-002", "Audit Associate", "Big4", "Audit Associate\nMust be a Hong Kong permanent resident.", "not stated"),
    ("my-003", "Risk Analyst", "Bank", "Risk Analyst\nRight to work in Hong Kong. Cantonese preferred.", "not stated"),
]


def jobs_df():
    rows = []
    for jid, title, company, text, deadline in POSTS:
        out = extract.analyze(text, persona=demo.PERSONAS[demo.DEFAULT_PERSONA], use_llm=False)
        rows.append({"id": jid, "title": title, "company": company, "raw_text": text, "deadline": deadline,
                     "crawled_at": "2026-12-01", "status": "todo", "applied_at": "", "override": "",
                     "override_reason": "", "url": "", "out": out, "sys_verdict": out["verdict"],
                     "verdict": out["verdict"]})
    return pd.DataFrame(rows)


def box():
    marked = []
    return assistant.Toolbox(jobs_df(), PROFILE, marked.append, today=TODAY), marked


def call(name, **args):
    return {"id": f"c_{name}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


class Script:
    """依次返回预设的 assistant 消息，并记录模型每次看到的对话。"""

    def __init__(self, *msgs):
        self.msgs = list(msgs)
        self.seen = []

    def __call__(self, messages, tools):
        self.seen.append([dict(m) for m in messages])
        return self.msgs.pop(0)


def test_tools_reflect_rule_verdicts():
    tb, _ = box()
    listed = tb.list_jobs(verdict="all")
    by_id = {j["id"]: j["verdict"] for j in listed["jobs"]}
    assert by_id == {"my-001": "Apply", "my-002": "Not eligible", "my-003": "Check first"}
    detail = tb.get_job("my-002")
    assert any("permanent resident" in e["quote"] for e in detail["evidence"])
    assert "error" in tb.get_job("nope")


def test_plan_days_excludes_reject():
    tb, _ = box()
    p = tb.plan_days(days=30)
    ids = [j["id"] for d in p["days"] for j in d["jobs"]]
    assert "my-002" not in ids and set(ids) == {"my-001", "my-003"}
    assert p["excluded_not_eligible"] == 1


def test_agent_loop_calls_tools_then_answers():
    tb, marked = box()
    script = Script(
        {"content": "", "tool_calls": [call("list_jobs", verdict="confirm")]},
        {"content": "", "tool_calls": [call("hr_email_brief", job_id="my-003")]},
        {"content": "Dear Hiring Team, ..."},
    )
    out = assistant.run([{"role": "user", "content": "帮我给需要确认的岗位写封邮件"}], tb, chat_fn=script)
    assert [s["tool"] for s in out["steps"]] == ["list_jobs", "hr_email_brief"]
    assert out["reply"].startswith("Dear")
    # 第三次调用时，模型能看到前两次工具的结果
    tool_msgs = [m for m in script.seen[2] if m["role"] == "tool"]
    assert len(tool_msgs) == 2 and "Risk Analyst" in tool_msgs[1]["content"]
    assert marked == []


def test_mark_applied_only_when_called():
    tb, marked = box()
    script = Script({"content": "", "tool_calls": [call("mark_applied", job_id="my-001")]},
                    {"content": "已标记"})
    out = assistant.run([{"role": "user", "content": "Acme 那个我投了"}], tb, chat_fn=script)
    assert marked == ["my-001"] and tb.changed
    assert out["steps"][0]["result"]["ok"]


def test_step_limit_stops_runaway_loop():
    tb, _ = box()
    looping = Script(*[{"content": "", "tool_calls": [call("list_jobs")]} for _ in range(10)])
    out = assistant.run([{"role": "user", "content": "hi"}], tb, chat_fn=looping, max_steps=3)
    assert len(out["steps"]) == 3 and "too many steps" in out["reply"]


def test_bad_arguments_return_error_not_crash():
    tb, _ = box()
    bad = {"id": "x", "type": "function", "function": {"name": "get_job", "arguments": "{oops"}}
    script = Script({"content": "", "tool_calls": [bad]}, {"content": "抱歉"})
    out = assistant.run([{"role": "user", "content": "?"}], tb, chat_fn=script)
    assert "error" in out["steps"][0]["result"]
