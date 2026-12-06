"""我的岗位：每个岗位一张卡片，一句话结论；展开看原文依据、HR 问题，标记已投递或改判。"""
import streamlit as st

import demo
import store
import ui

profile = store.load_profile()
jobs = ui.my_jobs(profile)

ui.page_header("我的岗位", "每个岗位一句话结论。展开看原文里的依据、可以问 HR 的问题，投完记得标记。")

if "just_added" in st.session_state:
    st.toast(f"已加入 {st.session_state.pop('just_added')}", icon="✅")

if jobs.empty:
    st.info("还没有岗位。粘贴一条职位描述，或导入示例岗位试试。")
    st.page_link("views/add_job.py", label="添加岗位", icon=":material/add_circle:")
    ui.sidebar_footer(profile)
    st.stop()

live = jobs[jobs["status"] != store.STATUS_REMOVED]
todo = live[live["status"] == store.STATUS_TODO]
applied = live[live["status"] == store.STATUS_APPLIED]

hint = {"apply": "没有对你构成障碍的硬性条件", "confirm": "有条件写得不清楚，先问 HR", "reject": "有不符合你的硬性要求"}
ui.stat_cards([(demo.VERDICT_CN[v], int((todo["verdict"] == v).sum()), demo.VERDICT_COLOR[v], hint[v])
               for v in demo.VERDICTS] + [("已投递", len(applied), demo.NOTE_COLOR, "投完点一下，日程里自动划掉")])

views = {"待处理": todo, "可投": todo[todo["verdict"] == "apply"],
         "需确认": todo[todo["verdict"] == "confirm"], "不符合": todo[todo["verdict"] == "reject"],
         "已投递": applied}
pick = st.radio("筛选", list(views), horizontal=True, label_visibility="collapsed",
                format_func=lambda k: f"{k}  {len(views[k])}")
shown = views[pick].copy()
shown["_o"] = shown["verdict"].map({"apply": 0, "confirm": 1, "reject": 2})
shown = shown.sort_values(["_o", "crawled_at"], ascending=[True, False])

if shown.empty:
    st.caption("这里没有岗位。")
open_id = st.session_state.get("open_id")
for _, r in shown.iterrows():
    with st.container(border=True):
        c1, c2 = st.columns([6, 1], vertical_alignment="center")
        c1.markdown(ui.job_card_html(r), unsafe_allow_html=True)
        is_open = r["id"] == open_id
        if c2.button("收起 ▲" if is_open else "详情 ▼", key=f"open_{r['id']}", **ui.FULL):
            st.session_state["open_id"] = None if is_open else r["id"]
            st.rerun()
        if is_open:
            st.divider()
            ui.detail(r, profile, key=r["id"])

ui.sidebar_footer(profile)
