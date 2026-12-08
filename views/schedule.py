"""投递日程：写明截止日的按日期，滚动招聘按建议投递日，每天不超过上限。"""
import datetime as dt
import html

import streamlit as st

import demo
import plan as plan_mod
import store
import ui
from i18n import T

profile = store.load_profile()
jobs = ui.my_jobs(profile)

rd, pdn = profile["rolling_days"], profile["per_day"]
ui.page_header(T("Schedule", "投递日程"),
               T(f"Jobs you are not eligible for are left out. Jobs with a deadline are placed on that date. "
                 f"Jobs without one get a suggested date: within {rd} days of adding them, at most {pdn} a day. "
                 f"You can change both in My profile.",
                 f"不符合的岗位已排除。写明截止日的按日期排；没写截止日的按“加入后 {rd} 天内投、每天最多 {pdn} 份”"
                 f"排出建议投递日，可以在“我的画像”里调整。"))

todo = jobs[(jobs["status"] == store.STATUS_TODO)] if len(jobs) else jobs
if todo.empty:
    st.info(T("No jobs waiting to be applied for.", "还没有待投的岗位。"))
    st.page_link("views/add_job.py", label=T("Add a job", "添加岗位"), icon="➕")
    ui.sidebar_footer(profile)
    st.stop()

today = dt.date.today()
rows = todo[["id", "company", "title", "verdict", "deadline", "crawled_at"]].to_dict("records")
built = plan_mod.build_plan(rows, today=today, rolling_days=int(profile["rolling_days"]),
                            per_day=int(profile["per_day"]))
items = [x for x in built["scheduled"] if not x["expired"]]

week_end = today + dt.timedelta(days=6)
this_week = [x for x in items if x["due"] <= week_end]
ui.stat_cards([
    (T("Due today", "今天要投"), sum(1 for x in items if x["due"] == today), demo.NOTE_COLOR,
     T("Deadlines and suggested dates", "包括截止日和建议投递日")),
    (T("Next 7 days", "未来 7 天"), len(this_week), None, T("Within your daily limit", "按每日上限排好")),
    (T("With a deadline", "写明截止日"), sum(1 for x in items if x["bucket"] == "deadline"), demo.VERDICT_COLOR["confirm"],
     T("Gone once missed: do these first", "错过就没有了，优先")),
    (T("Left out", "已排除"), len(built["dropped"]), demo.VERDICT_COLOR["reject"],
     T("Jobs you are not eligible for", "不符合你条件的岗位不进日程")),
])

if built["counts"]["late"]:
    late = built["counts"]["late"]
    st.warning(T(f"{late} job(s) fall after their suggested date because the daily limit is full. "
                 "Raise the daily limit, or drop some “Check first” jobs.",
                 f"有 {late} 个岗位排到了建议时间之后——每天能投的份数不够，可以提高每日上限，或先放掉一些“需确认”的岗位。"))

WEEKDAY = [T(e, "周" + z) for e, z in zip(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], "一二三四五六日")]
by_day: dict = {}
for x in items:
    by_day.setdefault(x["due"], []).append(x)
info = jobs.set_index("id")

for d in sorted(by_day):
    when = (f'<span class="today">{T("Today", "今天")}</span>' if d == today else
            T("Tomorrow", "明天") if d == today + dt.timedelta(days=1) else WEEKDAY[d.weekday()])
    n = len(by_day[d])
    st.markdown(f'<div class="js-day"><span class="n">{ui.fmt_date(d)}</span><span class="w">{when}</span>'
                f'<span class="w">{T(f"{n} job" + ("s" if n > 1 else ""), f"{n} 份")}</span></div>', unsafe_allow_html=True)
    for x in by_day[d]:
        r = info.loc[x["id"]]
        tag = (f'<span class="js-tag due">{T("Deadline", "截止日")}</span>' if x["bucket"] == "deadline"
               else f'<span class="js-tag">{T("Suggested date", "建议投递日")}</span>')
        if x["verdict"] == "confirm":
            tag += f'<span class="js-tag">{T("Ask HR first", "先问 HR")}</span>'
        with st.container(border=True):
            c1, c2 = st.columns([5, 1.2], vertical_alignment="center")
            c1.markdown(
                f'<div class="js-card" style="--c:{demo.VERDICT_COLOR[x["verdict"]]}">'
                f'<div>{demo.verdict_badge(x["verdict"], "0.78rem")}'
                f'<span class="js-title">{html.escape(demo.short(r["title"], 80))}</span></div>'
                f'<div class="js-meta"><span>{html.escape(demo.short(r["company"], 48))}</span>{tag}</div></div>',
                unsafe_allow_html=True)
            if c2.button(T("Applied", "已投递"), key=f"s_{x['id']}", **ui.FULL):
                store.mark_applied(x["id"])
                st.rerun()

st.write("")
st.download_button(T("📅 Export to calendar (.ics)", "📅 导出到日历 (.ics)"), data=plan_mod.to_ics(built),
                   file_name="jobsieve.ics", mime="text/calendar",
                   help=T("Import into Google Calendar, Outlook or Apple Calendar; reminds you 3 days before each date",
                          "导入 Google 日历 / Outlook / 苹果日历，每个投递日前 3 天提醒"))

ui.sidebar_footer(profile)
