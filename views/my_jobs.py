"""我的岗位：每个岗位一张卡片，一句话结论；展开看原文依据、HR 问题，标记已投递或改判。"""
import streamlit as st

import demo
import store
import ui

profile = store.load_profile()
jobs = ui.my_jobs(profile)

ui.page_header("My jobs", "One-line result per job. Open a job to see the evidence and the questions to ask HR. Mark it once you have applied.")

if "just_added" in st.session_state:
    st.toast(f"Added {st.session_state.pop('just_added')}", icon="✅")

if jobs.empty:
    st.info("No jobs yet. Paste a job description, or import some sample jobs.")
    st.page_link("views/add_job.py", label="Add a job", icon=":material/add_circle:")
    ui.sidebar_footer(profile)
    st.stop()

live = jobs[jobs["status"] != store.STATUS_REMOVED]
todo = live[live["status"] == store.STATUS_TODO]
applied = live[live["status"] == store.STATUS_APPLIED]

hint = {"apply": "Nothing in it blocks you", "confirm": "Some conditions are unclear; ask HR", "reject": "Has a hard requirement you do not meet"}
ui.stat_cards([(demo.VERDICT_CN[v], int((todo["verdict"] == v).sum()), demo.VERDICT_COLOR[v], hint[v])
               for v in demo.VERDICTS] + [("Applied", len(applied), demo.NOTE_COLOR, "Mark it and the schedule updates")])

views = {"To do": todo, "Apply": todo[todo["verdict"] == "apply"],
         "Check first": todo[todo["verdict"] == "confirm"], "Not eligible": todo[todo["verdict"] == "reject"],
         "Applied": applied}
pick = st.radio("Filter", list(views), horizontal=True, label_visibility="collapsed",
                format_func=lambda k: f"{k}  {len(views[k])}")
shown = views[pick].copy()
shown["_o"] = shown["verdict"].map({"apply": 0, "confirm": 1, "reject": 2})
shown = shown.sort_values(["_o", "crawled_at"], ascending=[True, False])

if shown.empty:
    st.caption("No jobs here.")
open_id = st.session_state.get("open_id")
for _, r in shown.iterrows():
    with st.container(border=True):
        c1, c2 = st.columns([5, 1.2], vertical_alignment="center")
        c1.markdown(ui.job_card_html(r), unsafe_allow_html=True)
        is_open = r["id"] == open_id
        if c2.button("Hide ▲" if is_open else "Details ▼", key=f"open_{r['id']}", **ui.FULL):
            st.session_state["open_id"] = None if is_open else r["id"]
            st.rerun()
        if is_open:
            st.divider()
            ui.detail(r, profile, key=r["id"])

ui.sidebar_footer(profile)
