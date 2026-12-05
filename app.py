"""Streamlit 看板：录入 → 判定 → 排期 → 导出。

启动：streamlit run app.py
没有 API key 时自动只用规则层（降级），界面会标注"规则层"。
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pandas as pd
import streamlit as st

import extract
import plan as plan_mod

DATA = Path(__file__).parent / "data"
JOBS = DATA / "jobs.csv"
VERDICTS = DATA / "verdicts.json"

JOB_COLS = ["id", "keyword", "company", "title", "url", "raw_text", "deadline", "crawled_at"]

st.set_page_config(page_title="JD Triage", layout="wide")


def load_jobs() -> pd.DataFrame:
    if JOBS.exists():
        return pd.read_csv(JOBS).fillna("")
    DATA.mkdir(exist_ok=True)
    pd.DataFrame(columns=JOB_COLS).to_csv(JOBS, index=False)
    return pd.DataFrame(columns=JOB_COLS)


def save_jobs(df: pd.DataFrame) -> None:
    df[JOB_COLS].to_csv(JOBS, index=False)


def persona() -> dict:
    st.sidebar.header("Applicant profile")
    residency = st.sidebar.selectbox("Residency", ["non_permanent", "permanent"], index=0)
    cantonese = st.sidebar.selectbox("Spoken Cantonese", ["limited", "none", "fluent"], index=0)
    grad_year = st.sidebar.number_input("Graduation year", 2024, 2032, 2027)
    needs_sponsorship = st.sidebar.checkbox("Needs visa sponsorship", value=True)
    return {
        "residency": residency,
        "cantonese": cantonese,
        "mandarin": "fluent",
        "graduation_year": int(grad_year),
        "needs_sponsorship": needs_sponsorship,
    }


def pdf_text(data: bytes) -> str:
    """抽取带文字层 PDF 的正文；扫描件没有文字层，直接报错而不是静默返回空串。"""
    import pymupdf  # 延迟导入：不装 pymupdf 也能只跑规则层

    with pymupdf.open(stream=data, filetype="pdf") as doc:
        text = "\n".join(page.get_text() for page in doc)
    if not text.strip():
        raise ValueError("PDF 里没有文字层（可能是扫描件），请粘贴正文")
    return text.strip()


st.title("JD Triage — eligibility screening and deadline planning")
st.caption(
    "Rules first, LLM only for ambiguous wording. Every reject must quote the posting. "
    f"LLM: {'available' if extract.llm_available() else 'not configured → rules-only mode'}"
)

p = persona()
jobs = load_jobs()

tab_add, tab_judge, tab_plan = st.tabs(["1 · 录入", "2 · 判定", "3 · 排期与导出"])

# ---------------- 1 录入 ----------------
with tab_add:
    st.subheader("粘贴 JD（一次一条）")
    st.caption("截止日必填：招聘正文通常不含日期。确实没有就填 not stated，该岗位会进入「待补截止日」。")

    uploaded = st.file_uploader("或上传 PDF（仅支持带文字层的，不做 OCR）", type=["pdf"])
    if uploaded is not None:
        try:
            st.session_state["raw_default"] = pdf_text(uploaded.read())
            st.success(f"已从 PDF 提取 {len(st.session_state['raw_default'])} 字，填入下方文本框待确认")
        except Exception as exc:
            st.error(f"PDF 读取失败：{exc}")

    with st.form("add_job", clear_on_submit=True):
        c1, c2, c3 = st.columns([2, 2, 1])
        company = c1.text_input("Company")
        title = c2.text_input("Title")
        deadline = c3.text_input("Closing date *", placeholder="2026-12-05 或 not stated")
        raw = st.text_area("Job description text", height=200, value=st.session_state.get("raw_default", ""))
        keyword = st.selectbox("Source keyword", ["graduate", "entry level", "trainee", "應屆", "見習"])
        submitted = st.form_submit_button("Add")

    if submitted:
        if not raw.strip():
            st.error("正文不能为空")
        elif not deadline.strip():
            st.error("截止日必填：填日期，或填 not stated")
        else:
            new_id = f"job-{len(jobs) + 1:03d}"
            row = {
                "id": new_id, "keyword": keyword, "company": company, "title": title,
                "url": "", "raw_text": raw.strip(), "deadline": deadline.strip(),
                "crawled_at": dt.date.today().isoformat(),
            }
            jobs = pd.concat([jobs, pd.DataFrame([row])], ignore_index=True)
            save_jobs(jobs)
            st.session_state.pop("raw_default", None)
            st.success(f"已加入 {new_id}（共 {len(jobs)} 条）")

    st.metric("已录入", f"{len(jobs)} 条")
    if len(jobs):
        st.dataframe(jobs[["id", "company", "title", "deadline"]], use_container_width=True, height=240)

# ---------------- 2 判定 ----------------
with tab_judge:
    st.subheader("三分类判定")
    if st.button("运行判定", type="primary", disabled=len(jobs) == 0):
        with st.spinner("判定中…"):
            results = []
            for _, r in jobs.iterrows():
                out = extract.analyze(str(r["raw_text"]), persona=p, use_llm=True)
                results.append({
                    "id": r["id"], "company": r["company"], "title": r["title"],
                    "verdict": out["verdict"],
                    "L": out["L"] or "", "E": out["E"] or "", "G": out["G"] or "",
                    "evidence": " | ".join(f"[{e['field']}] {e['quote']}" for e in out["evidence"]),
                    "hr_question": " ".join(out["hr_questions"]),
                    "source": out["source"], "latency_ms": out["latency_ms"],
                })
        VERDICTS.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        st.session_state["results"] = results
        st.success(f"完成 {len(results)} 条")

    results = st.session_state.get("results", [])
    if results:
        df = pd.DataFrame(results)
        st.dataframe(df, use_container_width=True, height=360)
        c = df["verdict"].value_counts()
        cols = st.columns(3)
        for col, name in zip(cols, ["apply", "confirm", "reject"]):
            col.metric(name, int(c.get(name, 0)))
        st.download_button("下载 verdicts.json", json.dumps(results, ensure_ascii=False, indent=2),
                           file_name="verdicts.json", mime="application/json")

# ---------------- 3 排期 ----------------
with tab_plan:
    st.subheader("按截止日排期")
    results = st.session_state.get("results", [])
    if not results:
        st.info("先在「判定」页运行判定。")
    else:
        rows = []
        for r in results:
            job = jobs[jobs["id"] == r["id"]]
            rows.append({
                "id": r["id"], "company": r["company"], "title": r["title"],
                "verdict": r["verdict"],
                "deadline": job["deadline"].iloc[0] if len(job) else "",
            })
        built = plan_mod.build_plan(rows)
        c = built["counts"]
        m = st.columns(4)
        m[0].metric("已排期", c["scheduled"])
        m[1].metric("待补截止日", c["needs_deadline"])
        m[2].metric("已排除", c["dropped"])
        m[3].metric("同日冲突", c["same_day"])

        if built["scheduled"]:
            st.dataframe(pd.DataFrame([{
                "rank": x["rank"], "due": x["due"].isoformat(), "days_left": x["days_left"],
                "urgency": x["urgency"], "conflict": x.get("conflict") or "",
                "company": x.get("company", ""), "title": x.get("title", ""), "verdict": x["verdict"],
            } for x in built["scheduled"]]), use_container_width=True, height=320)

        if built["needs_deadline"]:
            st.warning("以下岗位缺截止日，未进入日程：" + "、".join(x["id"] for x in built["needs_deadline"]))

        d1, d2 = st.columns(2)
        d1.download_button("下载日历 (.ics)", plan_mod.to_ics(built), file_name="jd_plan.ics",
                           mime="text/calendar", disabled=not built["scheduled"])
        if built["scheduled"]:
            d2.download_button("下载清单 (.csv)",
                               pd.DataFrame(built["scheduled"]).to_csv(index=False).encode("utf-8-sig"),
                               file_name="jd_plan.csv", mime="text/csv")
