"""投递日程：写明截止日的按日期，滚动招聘按建议投递日，每天不超过上限。"""
import datetime as dt
import html

import streamlit as st

import demo
import plan as plan_mod
import store
import ui

profile = store.load_profile()
jobs = ui.my_jobs(profile)

ui.page_header("Schedule", f"Jobs you are not eligible for are left out. Jobs with a deadline are placed on that date. "
               f"Jobs without one get a suggested date: within {profile['rolling_days']} days of adding them, "
               f"at most {profile['per_day']} a day. You can change both in My profile.")

todo = jobs[(jobs["status"] == store.STATUS_TODO)] if len(jobs) else jobs
if todo.empty:
    st.info("No jobs waiting to be applied for.")
    st.page_link("views/add_job.py", label="Add a job", icon="➕")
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
    ("Due today", sum(1 for x in items if x["due"] == today), demo.NOTE_COLOR, "Deadlines and suggested dates"),
    ("Next 7 days", len(this_week), None, "Within your daily limit"),
    ("With a deadline", sum(1 for x in items if x["bucket"] == "deadline"), demo.VERDICT_COLOR["confirm"], "Gone once missed: do these first"),
    ("Left out", len(built["dropped"]), demo.VERDICT_COLOR["reject"], "Jobs you are not eligible for"),
])

if built["counts"]["late"]:
    st.warning(f"{built['counts']['late']} job(s) fall after their suggested date because the daily limit is full. "
               "Raise the daily limit, or drop some “Check first” jobs.")

WEEKDAY = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
by_day: dict = {}
for x in items:
    by_day.setdefault(x["due"], []).append(x)
info = jobs.set_index("id")

for d in sorted(by_day):
    when = ('<span class="today">Today</span>' if d == today else
            "Tomorrow" if d == today + dt.timedelta(days=1) else WEEKDAY[d.weekday()])
    n = len(by_day[d])
    st.markdown(f'<div class="js-day"><span class="n">{d.day} {d:%b}</span><span class="w">{when}</span>'
                f'<span class="w">{n} job{"s" if n > 1 else ""}</span></div>', unsafe_allow_html=True)
    for x in by_day[d]:
        r = info.loc[x["id"]]
        tag = ('<span class="js-tag due">Deadline</span>' if x["bucket"] == "deadline"
               else '<span class="js-tag">Suggested date</span>')
        if x["verdict"] == "confirm":
            tag += '<span class="js-tag">Ask HR first</span>'
        with st.container(border=True):
            c1, c2 = st.columns([5, 1.2], vertical_alignment="center")
            c1.markdown(
                f'<div class="js-card" style="--c:{demo.VERDICT_COLOR[x["verdict"]]}">'
                f'<div>{demo.verdict_badge(x["verdict"], "0.78rem")}'
                f'<span class="js-title">{html.escape(demo.short(r["title"], 80))}</span></div>'
                f'<div class="js-meta"><span>{html.escape(demo.short(r["company"], 48))}</span>{tag}</div></div>',
                unsafe_allow_html=True)
            if c2.button("Applied", key=f"s_{x['id']}", **ui.FULL):
                store.mark_applied(x["id"])
                st.rerun()

st.write("")
st.download_button("📅 Export to calendar (.ics)", data=plan_mod.to_ics(built), file_name="jobsieve.ics", mime="text/calendar",
                   help="Import into Google Calendar, Outlook or Apple Calendar; reminds you 3 days before each date")

ui.sidebar_footer(profile)
