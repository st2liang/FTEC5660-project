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

ui.page_header("投递日程", f"不符合的岗位已排除。写明截止日的按日期排；没写截止日的按“加入后 {profile['rolling_days']} 天内投、"
               f"每天最多 {profile['per_day']} 份”排出建议投递日，可以在“我的画像”里调整。")

todo = jobs[(jobs["status"] == store.STATUS_TODO)] if len(jobs) else jobs
if todo.empty:
    st.info("还没有待投的岗位。")
    st.page_link("views/add_job.py", label="添加岗位", icon="➕")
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
    ("今天要投", sum(1 for x in items if x["due"] == today), demo.NOTE_COLOR, "包括截止日和建议投递日"),
    ("未来 7 天", len(this_week), None, "按每日上限排好"),
    ("写明截止日", sum(1 for x in items if x["bucket"] == "deadline"), demo.VERDICT_COLOR["confirm"], "错过就没有了，优先"),
    ("已排除", len(built["dropped"]), demo.VERDICT_COLOR["reject"], "不符合你条件的岗位不进日程"),
])

if built["counts"]["late"]:
    st.warning(f"有 {built['counts']['late']} 个岗位排到了建议时间之后——每天能投的份数不够，"
               "可以提高每日上限，或先放掉一些“需确认”的岗位。")

WEEKDAY = "一二三四五六日"
by_day: dict = {}
for x in items:
    by_day.setdefault(x["due"], []).append(x)
info = jobs.set_index("id")

for d in sorted(by_day):
    when = ('<span class="today">今天</span>' if d == today else
            "明天" if d == today + dt.timedelta(days=1) else f"周{WEEKDAY[d.weekday()]}")
    st.markdown(f'<div class="js-day"><span class="n">{d.month}月{d.day}日</span><span class="w">{when}</span>'
                f'<span class="w">{len(by_day[d])} 份</span></div>', unsafe_allow_html=True)
    for x in by_day[d]:
        r = info.loc[x["id"]]
        tag = ('<span class="js-tag due">截止日</span>' if x["bucket"] == "deadline"
               else '<span class="js-tag">建议投递日</span>')
        if x["verdict"] == "confirm":
            tag += '<span class="js-tag">先问 HR</span>'
        with st.container(border=True):
            c1, c2 = st.columns([6, 1], vertical_alignment="center")
            c1.markdown(
                f'<div class="js-card" style="--c:{demo.VERDICT_COLOR[x["verdict"]]}">'
                f'<div>{demo.verdict_badge(x["verdict"], "0.78rem")}'
                f'<span class="js-title">{html.escape(demo.short(r["title"], 80))}</span></div>'
                f'<div class="js-meta"><span>{html.escape(demo.short(r["company"], 48))}</span>{tag}</div></div>',
                unsafe_allow_html=True)
            if c2.button("已投递", key=f"s_{x['id']}", **ui.FULL):
                store.mark_applied(x["id"])
                st.rerun()

st.write("")
st.download_button("📅 导出到日历 (.ics)", data=plan_mod.to_ics(built), file_name="jobsieve.ics", mime="text/calendar",
                   help="导入 Google 日历 / Outlook / 苹果日历，每个投递日前 3 天提醒")

ui.sidebar_footer(profile)
