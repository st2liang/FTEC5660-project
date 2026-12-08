"""职筛 JobSieve：岗位资格筛查与投递排期。

启动：streamlit run app.py
没有 API key 时自动只用规则层，全部功能可离线使用。

产品页面（用户日常使用）：
  我的岗位 ：每个岗位一句结论，点开看原文依据、HR 问题，标记已投递或改判
  添加岗位 ：粘贴职位描述或上传 PDF，马上出结论
  投递日程 ：截止日 + 滚动招聘建议投递日，每天不超过上限，可导出日历
  问职筛   ：右下角浮窗里的对话助手，通过工具查岗位、排日程、起草 HR 邮件、标记已投递（需要 API key）
  我的画像 ：身份、粤语、毕业年份、是否需担保；只存在本机
后台（讲解用）：
  数据与评测：样本统计、画像对比、评测、压力测试、抽取过程（自我纠错）
"""
import streamlit as st

import chat_widget
import store
import ui
from i18n import T

st.set_page_config(page_title="JobSieve", page_icon="🎯", layout="wide")
ui.apply_style()
ui.lang_switch()

first_run = not store.has_profile()
pages = {
    "JobSieve": [
        st.Page("views/my_jobs.py", title=T("My jobs", "我的岗位"), icon=":material/work:", default=not first_run),
        st.Page("views/add_job.py", title=T("Add a job", "添加岗位"), icon=":material/add_circle:"),
        st.Page("views/schedule.py", title=T("Schedule", "投递日程"), icon=":material/calendar_month:"),
        st.Page("views/profile.py", title=T("My profile", "我的画像"), icon=":material/person:", default=first_run),
    ],
    T("Backstage (for walkthrough)", "后台（讲解用）"): [
        st.Page("views/backstage.py", title=T("Data & evaluation", "数据与评测"), icon=":material/analytics:"),
    ],
}
pg = st.navigation(pages)
# 问职筛浮窗：产品页面右下角常驻；首次使用（还没填画像）和后台不显示。
# 放在页面之前渲染：位置是固定的，页面里的 st.stop() 也不会把它吞掉。
if not first_run and pg.url_path != "backstage":
    chat_widget.render(store.load_profile())
pg.run()
