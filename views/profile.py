"""我的画像：首次使用时填写一次，修改后对全部岗位重新判定。"""
import streamlit as st

import demo
import store
import ui
from i18n import T

first = not store.has_profile()
profile = store.load_profile()

if first:
    ui.page_header(T("Welcome to JobSieve", "欢迎使用职筛"),
                   T("Hong Kong postings often say “fluent Cantonese”, “permanent residents only” or “no visa sponsorship”. "
                     "Before you apply, JobSieve shows which requirements actually block you, quotes the posting, "
                     "and suggests what to ask HR when the wording is unclear.",
                     "香港岗位常写着“粤语流利”“仅限永久居民”“不提供签证担保”。职筛帮你在投递前看清："
                     "哪些门槛对你真的构成障碍，原文怎么写的，拿不准的该怎么问 HR。"))
    steps = [(T("Tell us about you", "填写你的情况"), T("Residency, visa, Cantonese, graduation year: 30 seconds", "身份、签证、粤语、毕业年份，30 秒")),
             (T("Paste a job description", "粘贴职位描述"), T("Get a result with evidence from the posting", "马上得到结论和原文依据")),
             (T("Apply on schedule", "按日程投递"), T("Deadlines and suggested dates, exportable to your calendar", "截止日 + 建议投递日，可导入日历"))]
    st.markdown('<div class="js-steps">' + "".join(
        f'<div class="js-step"><span class="no">{i}</span><span class="t">{t}</span><div class="d">{d}</div></div>'
        for i, (t, d) in enumerate(steps, 1)) + "</div>", unsafe_allow_html=True)
else:
    ui.page_header(T("My profile", "我的画像"),
                   T("JobSieve uses these answers to decide whether a job's hard requirements block you. "
                     "Saving rechecks all your jobs.",
                     "职筛用这几项判断一个岗位的硬性条件是否对你构成障碍。修改后会对全部岗位重新判定。"))
st.caption(T("Your profile stays on this machine and is never sent to the model.", "画像只保存在本机，不会发给模型。"))

with st.form("profile"):
    c1, c2 = st.columns(2)
    residency = c1.radio(T("Hong Kong residency", "香港身份"), ["non_permanent", "permanent"], horizontal=True,
                         index=["non_permanent", "permanent"].index(profile["residency"]),
                         format_func={"non_permanent": T("Non-permanent (student visa / IANG)", "非永久居民（学生签证 / IANG）"),
                                      "permanent": T("HK permanent resident", "香港永久居民")}.get)
    needs = c2.radio(T("Work visa", "工作签证"), [True, False], horizontal=True,
                     index=0 if profile["needs_sponsorship"] else 1,
                     format_func={True: T("Needs employer sponsorship", "需要雇主担保"), False: T("Not needed", "不需要")}.get)
    c3, c4 = st.columns(2)
    cantonese = c3.radio(T("Cantonese", "粤语"), ["none", "limited", "fluent"], horizontal=True,
                         index=["none", "limited", "fluent"].index(profile["cantonese"]),
                         format_func={"none": T("None", "不会"), "limited": T("Basic", "基础"), "fluent": T("Fluent", "流利")}.get)
    grad = c4.number_input(T("Degree award year", "学位证书年份"), 2024, 2032, int(profile["graduation_year"]))
    st.markdown(T("**Scheduling**", "**排期习惯**"))
    c5, c6 = st.columns(2)
    rolling = c5.slider(T("For jobs without a deadline, apply within (days)", "没写截止日的岗位，加入后几天内投"), 3, 30, int(profile["rolling_days"]))
    per_day = c6.slider(T("Maximum applications per day", "每天最多投几份"), 1, 6, int(profile["per_day"]))
    saved = st.form_submit_button(T("Save", "保存") if not first else T("Save and start", "保存，开始使用"), type="primary")

if saved:
    new = {**profile, "residency": residency, "needs_sponsorship": needs, "cantonese": cantonese,
           "mandarin": "fluent", "graduation_year": int(grad), "rolling_days": rolling, "per_day": per_day}
    before = ui.my_jobs(profile) if not first else None
    store.save_profile(new)
    if first:
        st.switch_page("views/add_job.py")
    after = ui.my_jobs(new)
    changed = 0
    if before is not None and len(before):
        changed = int((before.set_index("id")["sys_verdict"] != after.set_index("id")["sys_verdict"]).sum())
    n = len(after)
    st.success(T(f"Saved. Rechecked {n} job(s) against your new profile"
                 + (f"; {changed} result(s) changed." if changed else "; no results changed."),
                 f"已保存，并按新画像重新判定了 {n} 个岗位" + (f"，其中 {changed} 个结论有变化。" if changed else "。")))
    profile = new

if not first:
    ui.sidebar_footer(profile)
