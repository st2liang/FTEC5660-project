"""我的岗位：每个岗位一张卡片，一句话结论；展开看原文依据、HR 问题，标记已投递或改判。"""
import streamlit as st

import demo
import store
import ui
from i18n import T, lang

profile = store.load_profile()
jobs = ui.my_jobs(profile)

ui.page_header(T("My jobs", "我的岗位"), T("One-line result per job. Open a job to see the evidence and the questions to ask HR. "
                                          "Mark it once you have applied.",
                                          "每个岗位一句话结论。展开看原文里的依据、可以问 HR 的问题，投完记得标记。"))

if "just_added" in st.session_state:
    st.toast(T("Added ", "已加入 ") + st.session_state.pop("just_added"), icon="✅")

if jobs.empty:
    st.info(T("No jobs yet. Paste a job description, or import some sample jobs.", "还没有岗位。粘贴一条职位描述，或导入示例岗位试试。"))
    st.page_link("views/add_job.py", label=T("Add a job", "添加岗位"), icon=":material/add_circle:")
    ui.sidebar_footer(profile)
    st.stop()

live = jobs[jobs["status"] != store.STATUS_REMOVED]
todo = live[live["status"] == store.STATUS_TODO]
applied = live[live["status"] == store.STATUS_APPLIED]

hint = {"apply": T("Nothing in it blocks you", "没有对你构成障碍的硬性条件"),
        "confirm": T("Some conditions are unclear; ask HR", "有条件写得不清楚，先问 HR"),
        "reject": T("Has a hard requirement you do not meet", "有不符合你的硬性要求")}
ui.stat_cards([(demo.vname(v), int((todo["verdict"] == v).sum()), demo.VERDICT_COLOR[v], hint[v])
               for v in demo.VERDICTS] + [(T("Applied", "已投递"), len(applied), demo.NOTE_COLOR, T("Mark it and the schedule updates", "投完点一下，日程里自动划掉"))])

# 键固定用英文，显示随语言变：切换语言后筛选项保持不变
views = {"todo": todo, "apply": todo[todo["verdict"] == "apply"], "confirm": todo[todo["verdict"] == "confirm"],
         "reject": todo[todo["verdict"] == "reject"], "applied": applied}
view_name = {"todo": T("To do", "待处理"), "applied": T("Applied", "已投递")}
# 选项文字变了 Streamlit 会重建单选框，所以每种语言各用一个 key，选中项另存一份带过去
cur = st.session_state.get("job_filter", "todo")
pick = st.radio(T("Filter", "筛选"), list(views), horizontal=True, label_visibility="collapsed",
                index=list(views).index(cur), key=f"job_filter_{lang()}",
                format_func=lambda k: f"{view_name.get(k) or demo.vname(k)}  {len(views[k])}")
st.session_state["job_filter"] = pick
shown = views[pick].copy()
shown["_o"] = shown["verdict"].map({"apply": 0, "confirm": 1, "reject": 2})
shown = shown.sort_values(["_o", "crawled_at"], ascending=[True, False])

if shown.empty:
    st.caption(T("No jobs here.", "这里没有岗位。"))
open_id = st.session_state.get("open_id")
for _, r in shown.iterrows():
    with st.container(border=True):
        c1, c2 = st.columns([5, 1.2], vertical_alignment="center")
        c1.markdown(ui.job_card_html(r), unsafe_allow_html=True)
        is_open = r["id"] == open_id
        if c2.button(T("Hide ▲", "收起 ▲") if is_open else T("Details ▼", "详情 ▼"), key=f"open_{r['id']}", **ui.FULL):
            st.session_state["open_id"] = None if is_open else r["id"]
            st.rerun()
        if is_open:
            st.divider()
            ui.detail(r, profile, key=r["id"])

ui.sidebar_footer(profile)
