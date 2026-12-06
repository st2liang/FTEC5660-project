"""我的画像：首次使用时填写一次，修改后对全部岗位重新判定。"""
import streamlit as st

import demo
import store
import ui

first = not store.has_profile()
profile = store.load_profile()

if first:
    ui.page_header("欢迎使用职筛", "香港岗位常写着“粤语流利”“仅限永久居民”“不提供签证担保”。职筛帮你在投递前看清："
                   "哪些门槛对你真的构成障碍，原文怎么写的，拿不准的该怎么问 HR。")
    st.markdown('''<div class="js-steps">
      <div class="js-step"><span class="no">1</span><span class="t">填写你的情况</span><div class="d">身份、签证、粤语、毕业年份，30 秒</div></div>
      <div class="js-step"><span class="no">2</span><span class="t">粘贴职位描述</span><div class="d">马上得到结论和原文依据</div></div>
      <div class="js-step"><span class="no">3</span><span class="t">按日程投递</span><div class="d">截止日 + 建议投递日，可导入日历</div></div>
    </div>''', unsafe_allow_html=True)
else:
    ui.page_header("我的画像", "职筛用这几项判断一个岗位的硬性条件是否对你构成障碍。修改后会对全部岗位重新判定。")
st.caption("画像只保存在本机，不会发给模型。")

with st.form("profile"):
    c1, c2 = st.columns(2)
    residency = c1.radio("香港身份", ["non_permanent", "permanent"], horizontal=True,
                         index=["non_permanent", "permanent"].index(profile["residency"]),
                         format_func={"non_permanent": "非永久居民（学生签证 / IANG）",
                                      "permanent": "香港永久居民"}.get)
    needs = c2.radio("工作签证", [True, False], horizontal=True,
                     index=0 if profile["needs_sponsorship"] else 1,
                     format_func={True: "需要雇主担保", False: "不需要"}.get)
    c3, c4 = st.columns(2)
    cantonese = c3.radio("粤语", ["none", "limited", "fluent"], horizontal=True,
                         index=["none", "limited", "fluent"].index(profile["cantonese"]),
                         format_func={"none": "不会", "limited": "基础", "fluent": "流利"}.get)
    grad = c4.number_input("学位证书年份", 2024, 2032, int(profile["graduation_year"]))
    st.markdown("**排期习惯**")
    c5, c6 = st.columns(2)
    rolling = c5.slider("没写截止日的岗位，加入后几天内投", 3, 30, int(profile["rolling_days"]))
    per_day = c6.slider("每天最多投几份", 1, 6, int(profile["per_day"]))
    saved = st.form_submit_button("保存" if not first else "保存，开始使用", type="primary")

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
    st.success(f"已保存，并按新画像重新判定了 {len(after)} 个岗位"
               + (f"，其中 {changed} 个结论有变化。" if changed else "。"))
    profile = new

if not first:
    ui.sidebar_footer(profile)
