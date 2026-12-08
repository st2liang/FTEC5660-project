"""添加岗位：粘贴职位描述（或上传 PDF），马上看到结论。"""
import streamlit as st

import demo
import store
import ui
from i18n import T

profile = store.load_profile()
persona = store.persona_of(profile)

ui.page_header(T("Add a job", "添加岗位"),
               T("Paste a job description from any job board and see right away whether anything in it blocks you. "
                 "Jobs without a deadline get a suggested application date.",
                 "从招聘网站复制职位描述粘贴进来，马上告诉你这个岗位对你有没有硬性障碍。没写截止日的岗位，职筛会帮你排一个建议投递日。"))


def pdf_text(data: bytes) -> str:
    import pymupdf
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        t = "\n".join(page.get_text() for page in doc)
    if not t.strip():
        raise ValueError(T("This PDF has no text layer (it may be a scan). Please paste the text instead.",
                           "这个 PDF 没有文字层（可能是扫描件），请直接粘贴正文"))
    return t.strip()


with st.expander(T("Import from PDF", "从 PDF 导入")):
    up = st.file_uploader(T("Upload a PDF with a text layer", "上传带文字层的 PDF"), type=["pdf"], label_visibility="collapsed")
    if up is not None:
        try:
            st.session_state["jd_text"] = pdf_text(up.read())
            st.success(T("Text extracted and filled in below", "已读取，正文已填入下方"))
        except Exception as exc:
            st.error(str(exc))

raw = st.text_area(T("Job description", "职位描述"), key="jd_text", height=220,
                   placeholder=T("Paste the full job description, including the Requirements section",
                                 "粘贴完整的职位描述，包括 Requirements / 任职要求 部分"))
c1, c2, c3 = st.columns([2, 2, 1.2])
company = c1.text_input(T("Company (optional)", "公司（可选）"), key="jd_company")
title = c2.text_input(T("Job title (optional, defaults to the first line)", "职位名称（可选，默认取第一行）"), key="jd_title")
deadline = c3.text_input(T("Deadline (optional)", "截止日（可选）"), placeholder="2027-01-31", key="jd_deadline")

if raw.strip():
    out = ui.analyze(raw, persona)
    st.markdown(f'<div class="js-label" style="margin-top:22px">{T("RESULT", "判定结果")}</div>', unsafe_allow_html=True)
    left, right = st.columns([1.45, 1], gap="large")
    with left:
        st.markdown(demo.highlight_html(raw, out, demo.code_labels()), unsafe_allow_html=True)
        st.caption(ui.legend())
    with right:
        st.markdown(f'<div class="js-panel">{demo.verdict_badge(out["verdict"], "1rem")}'
                    f'<div style="font-weight:650;margin-top:10px;color:#191919">{ui.html.escape(ui.headline(out))}</div>'
                    f'{ui.evidence_html(out)}</div>', unsafe_allow_html=True)
        st.write("")
        if st.button(T("Save to my jobs", "加入我的岗位"), type="primary", **ui.FULL):
            t = title or store.guess_title(raw)
            st.session_state["open_id"] = store.add_job(company, t, raw, deadline)
            st.session_state["just_added"] = demo.short(t, 30)
            for k in ("jd_text", "jd_company", "jd_title", "jd_deadline"):
                st.session_state.pop(k, None)
            st.switch_page("views/my_jobs.py")

st.write("")
with st.expander(T("No job at hand? Import some real JobsDB postings", "手边没有岗位？导入几条真实的 JobsDB 岗位试试"),
                 icon=":material/inventory_2:"):
    st.caption(T("Picks a set from the 50 real postings we collected, including jobs with deadlines, jobs to check "
                 "and jobs you are not eligible for.",
                 "从项目采集的 50 条真实岗位中挑出一组，包含写明截止日的、需要确认的和不符合的。"))
    if st.button(T("Import sample jobs", "导入示例岗位")):
        n = store.load_samples(persona)
        st.session_state["just_added"] = T(f"{n} sample jobs", f"{n} 个示例岗位")
        st.switch_page("views/my_jobs.py")

ui.sidebar_footer(profile)
