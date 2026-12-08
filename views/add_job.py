"""添加岗位：粘贴职位描述（或上传 PDF），马上看到结论。"""
import streamlit as st

import demo
import store
import ui

profile = store.load_profile()
persona = store.persona_of(profile)

ui.page_header("Add a job", "Paste a job description from any job board and see right away whether anything in it "
               "blocks you. Jobs without a deadline get a suggested application date.")


def pdf_text(data: bytes) -> str:
    import pymupdf
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        t = "\n".join(page.get_text() for page in doc)
    if not t.strip():
        raise ValueError("This PDF has no text layer (it may be a scan). Please paste the text instead.")
    return t.strip()


with st.expander("Import from PDF"):
    up = st.file_uploader("Upload a PDF with a text layer", type=["pdf"], label_visibility="collapsed")
    if up is not None:
        try:
            st.session_state["jd_text"] = pdf_text(up.read())
            st.success("Text extracted and filled in below")
        except Exception as exc:
            st.error(str(exc))

raw = st.text_area("Job description", key="jd_text", height=220,
                   placeholder="Paste the full job description, including the Requirements section")
c1, c2, c3 = st.columns([2, 2, 1.2])
company = c1.text_input("Company (optional)")
title = c2.text_input("Job title (optional, defaults to the first line)")
deadline = c3.text_input("Deadline (optional)", placeholder="2027-01-31")

if raw.strip():
    out = ui.analyze(raw, persona)
    st.markdown('<div class="js-label" style="margin-top:22px">RESULT</div>', unsafe_allow_html=True)
    left, right = st.columns([1.45, 1], gap="large")
    with left:
        st.markdown(demo.highlight_html(raw, out, ui.LABELS), unsafe_allow_html=True)
        st.caption(ui.LEGEND)
    with right:
        st.markdown(f'<div class="js-panel">{demo.verdict_badge(out["verdict"], "1rem")}'
                    f'<div style="font-weight:650;margin-top:10px;color:#191919">{ui.html.escape(ui.headline(out))}</div>'
                    f'{ui.evidence_html(out)}</div>', unsafe_allow_html=True)
        st.write("")
        if st.button("Save to my jobs", type="primary", **ui.FULL):
            t = title or store.guess_title(raw)
            st.session_state["open_id"] = store.add_job(company, t, raw, deadline)
            st.session_state["just_added"] = demo.short(t, 30)
            del st.session_state["jd_text"]
            st.switch_page("views/my_jobs.py")

st.write("")
with st.expander("No job at hand? Import some real JobsDB postings", icon=":material/inventory_2:"):
    st.caption("Picks a set from the 50 real postings we collected, including jobs with deadlines, jobs to check and jobs you are not eligible for.")
    if st.button("Import sample jobs"):
        n = store.load_samples(persona)
        st.session_state["just_added"] = f"{n} sample jobs"
        st.switch_page("views/my_jobs.py")

ui.sidebar_footer(profile)
