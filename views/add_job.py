"""添加岗位：粘贴职位描述（或上传 PDF），马上看到结论。"""
import streamlit as st

import demo
import store
import ui

profile = store.load_profile()
persona = store.persona_of(profile)

ui.page_header("添加岗位", "从招聘网站复制职位描述粘贴进来，马上告诉你这个岗位对你有没有硬性障碍。"
               "没写截止日的岗位，职筛会帮你排一个建议投递日。")


def pdf_text(data: bytes) -> str:
    import pymupdf
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        t = "\n".join(page.get_text() for page in doc)
    if not t.strip():
        raise ValueError("这个 PDF 没有文字层（可能是扫描件），请直接粘贴正文")
    return t.strip()


with st.expander("从 PDF 导入"):
    up = st.file_uploader("上传带文字层的 PDF", type=["pdf"], label_visibility="collapsed")
    if up is not None:
        try:
            st.session_state["jd_text"] = pdf_text(up.read())
            st.success("已读取，正文已填入下方")
        except Exception as exc:
            st.error(str(exc))

raw = st.text_area("职位描述", key="jd_text", height=220,
                   placeholder="粘贴完整的职位描述，包括 Requirements / 任职要求 部分")
c1, c2, c3 = st.columns([2, 2, 1.2])
company = c1.text_input("公司（可选）")
title = c2.text_input("职位名称（可选，默认取第一行）")
deadline = c3.text_input("截止日（可选）", placeholder="2027-01-31")

if raw.strip():
    out = ui.analyze(raw, persona)
    st.markdown('<div class="js-label" style="margin-top:22px">判定结果</div>', unsafe_allow_html=True)
    left, right = st.columns([1.45, 1], gap="large")
    with left:
        st.markdown(demo.highlight_html(raw, out, ui.LABELS), unsafe_allow_html=True)
        st.caption("红色 = 不符合你的条件　黄色 = 写得不清楚，需要确认　蓝色 = 记录一下，不影响结论")
    with right:
        st.markdown(f'<div class="js-panel">{demo.verdict_badge(out["verdict"], "1rem")}'
                    f'<div style="font-weight:650;margin-top:10px;color:#191919">{ui.html.escape(ui.headline(out))}</div>'
                    f'{ui.evidence_html(out)}</div>', unsafe_allow_html=True)
        st.write("")
        if st.button("加入我的岗位", type="primary", **ui.FULL):
            t = title or store.guess_title(raw)
            st.session_state["open_id"] = store.add_job(company, t, raw, deadline)
            st.session_state["just_added"] = demo.short(t, 30)
            del st.session_state["jd_text"]
            st.switch_page("views/my_jobs.py")

st.write("")
with st.expander("手边没有岗位？导入几条真实的 JobsDB 岗位试试", icon=":material/inventory_2:"):
    st.caption("从项目采集的 50 条真实岗位中挑出一组，包含写明截止日的、需要确认的和不符合的。")
    if st.button("导入示例岗位"):
        n = store.load_samples(persona)
        st.session_state["just_added"] = f"{n} 个示例岗位"
        st.switch_page("views/my_jobs.py")

ui.sidebar_footer(profile)
