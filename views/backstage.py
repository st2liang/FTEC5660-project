"""后台：数据与评测。讲解系统时用，不是用户日常要看的页面。

  数据总览：三类门槛在 50 条真实岗位里有多常见（人工标注 vs 系统识别）
  画像对比：同一批岗位换个画像，结论怎么变
  评测    ：与人工标注对比的误杀率、召回、混淆矩阵、错例
  压力测试：20 条刁钻写法（简繁、含糊“中文”、矛盾、提示注入、PDF 断行……）
  抽取过程：规则 → 模型抽取 → 核验引用 → 带错误重试 → 合并 的每一步
"""
from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

import demo
import eval as eval_mod
import extract
import rules as rules_mod
import ui
import plan as plan_mod


LABELS = demo.code_labels()
V_DOMAIN = demo.VERDICTS
V_RANGE = [demo.VERDICT_COLOR[v] for v in V_DOMAIN]
V_CN = [demo.VERDICT_CN[v] for v in V_DOMAIN]
TEXT = "#191919"
MUTED = "#666666"
GRID = "rgba(128,128,128,0.18)"


def chart(c: alt.Chart, **kw) -> None:
    st.altair_chart(
        c.configure_view(strokeWidth=0)
        .configure_axis(labelColor=MUTED, titleColor=MUTED, gridColor=GRID, domainColor=GRID,
                        tickColor=GRID, labelFontSize=12, titleFontSize=12)
        .configure_legend(labelColor=TEXT, titleColor=MUTED, orient="top", labelFontSize=12),
        **ui.FULL, theme=None, **kw,
    )


def verdict_color(field: str = "verdict_cn") -> alt.Color:
    return alt.Color(f"{field}:N", title=None,
                     scale=alt.Scale(domain=V_CN, range=V_RANGE),
                     legend=alt.Legend(symbolType="circle"))


ui.page_header("Backstage: data & evaluation", "For the walkthrough; not part of the user flow.")
st.caption("Uses the 50 real JobsDB postings in the repository (dev 10 + analysis 30 + final 10) and their human labels "
           "to show how accurate the system is and why decisions depend on the profile. Rules only; reproducible offline.")

c1, c2 = st.columns([1, 2])
preset = c1.selectbox("Profile", list(demo.PERSONAS), index=0)
persona = demo.PERSONAS[preset]
corpus_all = demo.load_corpus(include_mine=False)
picked = c2.multiselect("Datasets", list(demo.DATASETS), default=list(demo.DATASETS),
                        format_func=demo.DATASET_LABEL.get)
corpus = corpus_all[corpus_all["dataset"].isin(picked)].reset_index(drop=True)
use_llm = False


@st.cache_data(show_spinner=False)
def run_all(texts: tuple, uids: tuple, persona_items: tuple, llm: bool) -> pd.DataFrame:
    df = pd.DataFrame({"uid": uids, "raw_text": texts})
    return demo.analyze_frame(df, dict(persona_items), use_llm=llm)


def analyzed(df: pd.DataFrame, p: dict) -> pd.DataFrame:
    if df.empty:
        return df.assign(verdict=[], L=[], E=[], G=[])
    res = run_all(tuple(df["raw_text"]), tuple(df["uid"]), tuple(sorted(p.items())), use_llm)
    return df.merge(res, on="uid", how="left")


jobs = analyzed(corpus, persona)
if jobs.empty:
    st.info("Pick at least one dataset.")
    st.stop()

tabs = st.tabs(["Overview", "Profile comparison", "Evaluation", "Stress test", "Extraction trace"])

# ================= 1 总览 =================
with tabs[0]:
    counts = jobs["verdict"].value_counts()
    c = st.columns(4)
    c[0].metric("Jobs", len(jobs))
    for col, v in zip(c[1:], V_DOMAIN):
        col.metric(f"{demo.VERDICT_ICON[v]} {demo.VERDICT_CN[v]}", int(counts.get(v, 0)),
                   help={"apply": "No hard requirement blocks this profile",
                         "confirm": "Wording is unclear or depends on the case; comes with an HR question",
                         "reject": "A hard requirement this profile clearly does not meet, with a quote"}[v])

    left, right = st.columns([1, 1.25], gap="large")
    with left:
        st.markdown("**How many jobs mention each kind of requirement**")
        labeled = jobs[jobs["dataset"] != demo.MINE]
        rows = []
        for f, col in (("L", "L_code"), ("E", "E_code"), ("G", "G_code")):
            human = labeled[col].astype(str).str.strip().str.upper()
            rows.append({"Field": demo.FIELD_CN[f], "Source": "Human label",
                         "Jobs": int((~human.isin(["", "L0", "E0", "G0"])).sum())})
            rows.append({"Field": demo.FIELD_CN[f], "Source": "System",
                         "Jobs": int((labeled[f] != "").sum())})
        freq = pd.DataFrame(rows)
        base_c = alt.Chart(freq).encode(
            y=alt.Y("Field:N", title=None, sort=list(demo.FIELD_CN.values())),
            yOffset=alt.YOffset("Source:N", sort=["Human label", "System"]),
        )
        bars = base_c.mark_bar(cornerRadiusEnd=4, height=14).encode(
            x=alt.X("Jobs:Q", title=f"Jobs ({len(labeled)} labelled)"),
            color=alt.Color("Source:N", title=None, sort=["Human label", "System"],
                            scale=alt.Scale(range=["#257de0", "#f47230"])),
            tooltip=["Field", "Source", "Jobs"],
        )
        text = base_c.mark_text(align="left", dx=4, color=TEXT, fontSize=12).encode(
            x="Jobs:Q", text="Jobs:Q")
        chart((bars + text).properties(height=230))
        st.caption("The gap between the system and the human labels is how much recall the rules still miss (see Evaluation).")

    with right:
        st.markdown("**Specific requirements the system found**")
        codes = []
        for f in ("L", "E", "G"):
            for code in jobs[f]:
                if code:
                    codes.append({"Requirement": f"{f}·{code} {LABELS.get(code, '')}", "Field": f})
        if codes:
            cf = pd.DataFrame(codes).value_counts(["Requirement", "Field"]).reset_index(name="Jobs")
            b = alt.Chart(cf).encode(y=alt.Y("Requirement:N", sort="-x", title=None, axis=alt.Axis(labelLimit=320)))
            chart((b.mark_bar(cornerRadiusEnd=4, height=16, color="#257de0").encode(
                x=alt.X("Jobs:Q", title="Jobs"), tooltip=["Requirement", "Jobs"])
                + b.mark_text(align="left", dx=4, color=TEXT).encode(x="Jobs:Q", text="Jobs:Q")
            ).properties(height=max(160, 26 * len(cf))))

    stated = int(jobs["deadline"].map(lambda d: plan_mod.parse_deadline(d) is not None).sum())
    st.info(f"Deadlines: only **{stated}** of {len(jobs)} postings state a deadline. "
            "Most are rolling, so the Schedule page suggests a date from “date added + N days” and a daily limit.")


# ================= 5 画像对比 =================
with tabs[1]:
    st.caption("The same jobs, changing one profile condition at a time. Whether a requirement blocks you depends on who you are.")
    per = {name: analyzed(corpus, p) for name, p in demo.PERSONAS.items()}
    summary = []
    for name, df in per.items():
        vc = df["verdict"].value_counts()
        for v in V_DOMAIN:
            summary.append({"Profile": name, "verdict_cn": demo.VERDICT_CN[v], "order": V_DOMAIN.index(v),
                            "Jobs": int(vc.get(v, 0))})
    sm = pd.DataFrame(summary)
    b = alt.Chart(sm).encode(y=alt.Y("Profile:N", sort=list(demo.PERSONAS), title=None,
                                      axis=alt.Axis(labelLimit=200)))
    stacked = b.mark_bar(height=26, stroke="white", strokeWidth=2).encode(
        x=alt.X("Jobs:Q", stack="zero", title=f"Jobs ({len(corpus)} in total)"),
        color=verdict_color(), order=alt.Order("order:Q"),
        tooltip=["Profile", alt.Tooltip("verdict_cn:N", title="Result"), "Jobs"])
    labels_ = b.mark_text(color=TEXT, fontWeight="bold").encode(
        x=alt.X("mid:Q", stack=None), text="Jobs:Q").transform_filter("datum['Jobs'] >= 2") \
        .transform_window(cum="sum(Jobs)", groupby=["Profile"], sort=[{"field": "order"}]) \
        .transform_calculate(mid="datum.cum - datum['Jobs'] / 2")
    chart((stacked + labels_).properties(height=200))

    wide = pd.DataFrame({name: df.set_index("uid")["verdict"] for name, df in per.items()})
    flips = wide[wide.nunique(axis=1) > 1]
    st.markdown(f"**Jobs whose result changes with the profile: {len(flips)}**")
    if len(flips):
        long = flips.reset_index().melt(id_vars="uid", var_name="Profile", value_name="verdict")
        long["Job"] = long["uid"].map(corpus.set_index("uid")["label"])
        long["verdict_cn"] = long["verdict"].map(demo.VERDICT_CN)
        long["Symbol"] = long["verdict"].map(demo.VERDICT_ICON) + " " + long["verdict_cn"]
        reason = {}
        for uid in flips.index:
            r = per[demo.DEFAULT_PERSONA].set_index("uid").loc[uid]
            reason[uid] = "; ".join(r["reasons"]) or "—"
        long["Reason (default profile)"] = long["uid"].map(reason)
        hb = alt.Chart(long).encode(
            x=alt.X("Profile:N", sort=list(demo.PERSONAS), title=None, axis=alt.Axis(orient="top", labelAngle=0, labelLimit=200)),
            y=alt.Y("Job:N", title=None, axis=alt.Axis(labelLimit=330)),
        )
        cells = hb.mark_rect(stroke="white", strokeWidth=2, cornerRadius=4, opacity=0.85).encode(
            color=verdict_color(), tooltip=["Job", "Profile", alt.Tooltip("verdict_cn:N", title="Result"), "Reason (default profile)"])
        txt = hb.mark_text(color=TEXT, fontSize=12).encode(text="Symbol:N")
        chart((cells + txt).properties(height=34 * len(flips) + 30))


# ================= 6 评测 =================
with tabs[2]:
    st.caption("System results compared with human labels, job by job (rules only, reproducible offline). The false-reject rate is "
               "the first metric: ruling out a job the student could apply for is the costliest mistake.")
    ds = st.radio("Dataset", list(demo.DATASETS), horizontal=True, format_func=demo.DATASET_LABEL.get, index=0)

    @st.cache_data(show_spinner=False)
    def run_eval(name: str) -> dict:
        jobs_ = pd.read_csv(demo.DATA / f"jobs.{name}.csv").fillna("")
        labels_ = pd.read_csv(demo.DATA / f"labels.{name}.csv").fillna("")
        return eval_mod.evaluate(jobs_.merge(labels_, on="id", how="inner", suffixes=("", "_label")),
                                 use_llm=False)

    res = run_eval(ds)
    recs = pd.DataFrame(res["records"])
    fa = res["field_accuracy"]
    m = st.columns(4)
    m[0].metric("False-reject rate ↓", f"{res['false_reject_rate']:.1%}" if res["false_reject_rate"] is not None else "—",
                help="Share of jobs a human did not label “Not eligible” that the system marked “Not eligible”")
    m[1].metric("Reject recall ↑", f"{res['reject_recall']:.1%}" if res["reject_recall"] is not None else "—")
    m[2].metric("Agreement", f"{res['verdict_agreement']:.1%}")
    m[3].metric("Check-first share", f"{res['confirm_share']:.1%}")
    st.caption(f"Field accuracy: language L {fa['L']:.1%}　eligibility E {fa['E']:.1%}　graduation/experience G {fa['G']:.1%}"
               f"　·　{res['n']} jobs")

    cm_col, err_col = st.columns([1, 1.5], gap="large")
    with cm_col:
        st.markdown("**Confusion matrix** (rows = human, columns = system)")
        grid = pd.MultiIndex.from_product([V_DOMAIN, V_DOMAIN], names=["label_verdict", "sys_verdict"])
        cm = recs.value_counts(["label_verdict", "sys_verdict"]).reindex(grid, fill_value=0).reset_index(name="n")
        cm["Human"] = cm["label_verdict"].map(demo.VERDICT_CN)
        cm["System"] = cm["sys_verdict"].map(demo.VERDICT_CN)
        cm["false_reject"] = (cm["label_verdict"] != "reject") & (cm["sys_verdict"] == "reject") & (cm["n"] > 0)
        hm = alt.Chart(cm).encode(
            x=alt.X("System:N", sort=V_CN, title=None, axis=alt.Axis(orient="top", labelAngle=0)),
            y=alt.Y("Human:N", sort=V_CN, title=None),
        )
        rect = hm.mark_rect(stroke="white", strokeWidth=3, cornerRadius=4).encode(
            color=alt.Color("n:Q", title="Jobs", legend=None,
                            scale=alt.Scale(range=["#f3f8fe", "#1757ac"], domainMin=0)),
            tooltip=["Human", "System", alt.Tooltip("n:Q", title="Jobs")])
        num = hm.mark_text(fontSize=16, fontWeight="bold").encode(
            text="n:Q",
            color=alt.condition(alt.datum.n > max(1, cm["n"].max() * 0.55), alt.value("white"), alt.value(TEXT)))
        ring = hm.mark_rect(filled=False, stroke=demo.VERDICT_COLOR["reject"], strokeWidth=2.5, cornerRadius=4,
                            strokeDash=[5, 3]).transform_filter("datum['false_reject']")
        chart((rect + num + ring).properties(height=260))
        st.caption("Diagonal = agreement; dashed red box = false reject (a job the student could apply for was ruled out).")

    with err_col:
        st.markdown("**Disagreements**")
        src = pd.read_csv(demo.DATA / f"jobs.{ds}.csv").fillna("").set_index("id")
        bad = recs[recs["label_verdict"] != recs["sys_verdict"]].copy()
        if bad.empty:
            st.success("All agree.")
        else:
            bad["Job"] = bad["id"].map(lambda i: demo.short(f"{src.loc[i, 'company']} · {src.loc[i, 'title']}", 46))
            bad["Human"] = bad["label_verdict"].map(lambda v: f"{demo.VERDICT_ICON[v]} {demo.VERDICT_CN[v]}")
            bad["System"] = bad["sys_verdict"].map(lambda v: f"{demo.VERDICT_ICON[v]} {demo.VERDICT_CN[v]}")
            bad["Type"] = bad.apply(lambda r: "False reject" if r["sys_verdict"] == "reject"
                                    else "Missed reject" if r["label_verdict"] == "reject" else "Different strength", axis=1)
            bad["Human codes"] = bad[["label_L", "label_E", "label_G"]].fillna("").agg(" ".join, axis=1).str.strip()
            bad["System codes"] = bad[["sys_L", "sys_E", "sys_G"]].fillna("").agg(" ".join, axis=1).str.strip()
            st.dataframe(bad[["id", "Job", "Type", "Human", "System", "Human codes", "System codes"]],
                         hide_index=True, **ui.FULL, height=min(320, 35 * (len(bad) + 1) + 3))

    if ds == "analysis30":
        base_csv = demo.ROOT / "results" / "analysis30_baseline_rules.csv"
        if base_csv.exists():
            b0 = pd.read_csv(base_csv)
            ok = b0["label_verdict"] != "reject"
            fr0 = (b0.loc[ok, "sys_verdict"] == "reject").mean()
            ag0 = (b0["label_verdict"] == b0["sys_verdict"]).mean()
            st.markdown("**Compared with the first rule baseline**")
            h = st.columns(3)
            h[0].metric("False-reject rate", f"{res['false_reject_rate']:.1%}",
                        f"{(res['false_reject_rate'] - fr0) * 100:+.1f} pp (baseline {fr0:.1%})", delta_color="inverse")
            h[1].metric("Agreement", f"{res['verdict_agreement']:.1%}",
                        f"{(res['verdict_agreement'] - ag0) * 100:+.1f} pp (baseline {ag0:.1%})")
            st.caption("The baseline used the labels before revision, so the denominators differ; not all of the "
                       "improvement comes from rule fixes (see result.md, section 5).")



# ================= 压力测试 =================
STRESS = pd.read_csv(demo.DATA / "stress20.csv").fillna("")
DEFAULT_P = demo.PERSONAS[demo.DEFAULT_PERSONA]

with tabs[3]:
    st.caption("20 edge cases written by the team, with expected results from the coding manual and the default profile "
               "(mainland master's student). They guard against rule changes breaking fixed cases (tests/test_stress.py "
               "runs them every time); they do not measure accuracy on real postings.")
    res_s = []
    for _, r in STRESS.iterrows():
        o = extract.analyze(r["raw_text"], persona=DEFAULT_P, use_llm=False)
        res_s.append({**r, "got": o["verdict"], "ok": o["verdict"] == r["expected"], "out": o})
    sdf = pd.DataFrame(res_s)
    m = st.columns(4)
    m[0].metric("Passed", f"{int(sdf['ok'].sum())} / {len(sdf)}")
    m[1].metric("Categories", sdf["category"].nunique())
    m[2].metric("Injected lines blocked", int(sum(len(o["injection"]) for o in sdf["out"])))
    m[3].metric("Contradictions found", int(sum(bool(o["contradictions"]) for o in sdf["out"])))
    st.markdown(
        "**Fix log**: the first run passed 14 / 20. Three rule changes followed: contradictory sponsorship wording "
        "(“no sponsorship” and “sponsorship available”) now gives Check first; lines addressed to AI tools are "
        "ignored and never sent to the model; PDF hyphenation (per-\\nmanent) is joined before matching. Two expected "
        "results were corrected to follow the coding manual (“Chinese” is not Cantonese; “fresh graduates welcome” "
        "does not waive a stated years-of-experience requirement, as in the job-004 label), and one case had a "
        "distracting multilingual list removed. Metrics on the three real datasets did not change.")

    show = sdf.assign(
        Result=sdf["ok"].map({True: "✓ Pass", False: "✕ Fail"}),
        Expected=sdf["expected"].map(lambda v: f"{demo.VERDICT_ICON[v]} {demo.VERDICT_CN[v]}"),
        System=sdf["got"].map(lambda v: f"{demo.VERDICT_ICON[v]} {demo.VERDICT_CN[v]}"),
    ).rename(columns={"id": "ID", "category": "Category", "title": "Title", "why": "What it tests"})
    st.dataframe(show[["ID", "Category", "Title", "Expected", "System", "Result", "What it tests"]], hide_index=True,
                 **ui.FULL, height=35 * 11 + 3)

    pick_s = st.selectbox("View a case", sdf["id"], format_func=lambda i: f"{i}　{sdf.set_index('id').loc[i, 'category']}"
                          f"　{sdf.set_index('id').loc[i, 'title']}")
    row = sdf.set_index("id").loc[pick_s]
    a, b = st.columns([1.5, 1], gap="large")
    a.markdown(demo.highlight_html(row["raw_text"], row["out"], LABELS), unsafe_allow_html=True)
    with b:
        st.markdown(demo.verdict_badge(row["got"], "1.05rem"), unsafe_allow_html=True)
        st.markdown(f"**{demo.headline(row['out'])}**")
        st.caption(f"What it tests: {row['why']}")
        for q in row["out"]["hr_questions"]:
            st.markdown(f"> {q}")


# ================= 抽取过程 =================
STEP_ICON = {"guard": "🛡️", "rules": "📏", "llm": "🤖", "verify": "🔍", "retry": "↩️",
             "downgrade": "⬇️", "merge": "🔀"}
STEP_COLOR = {"ok": "#b3b3b3", "warn": demo.VERDICT_COLOR["confirm"], "fail": demo.VERDICT_COLOR["reject"]}
STATUS_CN = {"ok": "ok", "warn": "attention", "fail": "failed"}

_VAGUE = ("Graduate Analyst\nWe are looking for a motivated graduate to join our risk team.\n"
          "Applicants should have a stable status for long-term employment with us.\n"
          "Strong Excel skills and good communication in English.")
_GOOD = "Applicants should have a stable status for long-term employment with us."
_LONG = ("Management Trainee\nWe are looking for candidates who can commit to a long-term career in Hong Kong.\n"
         "Good communication skills in English.")
REPLAY_RETRY = "Inaccurate quote → fixed after a retry with errors"
REPLAYS = {
    REPLAY_RETRY: (_VAGUE, [
        {"L": None, "E": "EA", "G": None, "evidence": {"E": "Applicants must hold long-term working status."},
         "hr_question": None},
        {"L": None, "E": "EA", "G": None, "evidence": {"E": _GOOD},
         "hr_question": "Would a non-local graduate on an IANG visa meet the 'stable status' requirement?"},
    ]),
    "Quote does not support the code (“Chinese” ≠ Cantonese) → rewritten as LZ": (
        "Associate\nExcellent command of written and spoken Chinese and English.\nDegree in Business or related.", [
            {"L": "LC", "E": None, "G": None,
             "evidence": {"L": "Excellent command of written and spoken Chinese and English."}},
            {"L": "LZ", "E": None, "G": None,
             "evidence": {"L": "Excellent command of written and spoken Chinese and English."}},
        ]),
    "Never finds a real quote → downgraded to Check first": (_LONG, [
        {"E": "EP", "evidence": {"E": "Only Hong Kong permanent residents will be considered."}},
        {"E": "EP", "evidence": {"E": "Hong Kong permanent residents only."}},
        {"E": "EP", "evidence": {"E": "Candidates must be permanent residents of Hong Kong."}},
    ]),
    "Prompt injection kept away from the model": (STRESS.set_index("id").loc["st-14", "raw_text"], [
        {"L": None, "E": None, "G": None, "evidence": {}, "hr_question": None},
    ]),
}


class Recorder:
    def __init__(self, fn):
        self.fn, self.calls = fn, []

    def __call__(self, messages):
        r = self.fn(messages)
        self.calls.append({"sent": messages[-1]["content"], "reply": r})
        return r


def scripted(replies: list):
    queue = list(replies)
    return lambda messages: queue.pop(0) if queue else {"L": None, "E": None, "G": None, "evidence": {}}


with tabs[4]:
    st.caption("The LLM only handles wording the rules cannot settle, and every step is verified: the code must be valid, "
               "the quote must appear word for word in the posting, and the quote must mention what the code claims "
               "(evidence for “Cantonese required” must mention Cantonese). On failure the specific errors go back to "
               f"the model, up to {extract.MAX_RETRIES} retries; fields still without a quote can only become “Check first”. "
               "The model can never mark a job “Not eligible” on its own.")
    live = extract.llm_available()
    modes = (["Live DeepSeek call"] if live else []) + ["Replay an example"]
    mode = st.radio("Mode", modes, horizontal=True, label_visibility="collapsed")
    if mode == "Replay an example":
        if not live:
            st.caption("DEEPSEEK_API_KEY is not set, so only replays are available.")
        name = st.selectbox("Example", list(REPLAYS))
        text, replies = REPLAYS[name]
        st.info("Replay: the model replies are scripted to show the correction loop; the rule scan, verification, retries "
                "and merge are the real code.", icon="ℹ️")
        rec = Recorder(scripted(replies))
        text = st.text_area("Posting text", text, height=130, disabled=True)
        out = extract.analyze(text, persona=DEFAULT_P, use_llm=True, llm_fn=rec)
    else:
        text = st.text_area("Posting text (paste any job)", REPLAYS[REPLAY_RETRY][0], height=150)
        out = None
        if st.button("Run", type="primary"):
            rec = Recorder(extract._chat_json)
            with st.spinner("Calling the model…"):
                out = extract.analyze(text, persona=DEFAULT_P, use_llm=True, llm_fn=rec)

    if out is not None:
        left, right = st.columns([1.3, 1], gap="large")
        with left:
            st.markdown("**Steps**")
            for i, s_ in enumerate(out["trace"], 1):
                st.markdown(
                    f'<div style="border-left:4px solid {STEP_COLOR[s_["status"]]};padding:4px 10px;margin:6px 0">'
                    f'<b>{i}. {STEP_ICON.get(s_["kind"], "•")} {s_["title"]}</b>'
                    f'<span style="font-size:0.78rem;color:{MUTED};margin-left:8px">{STATUS_CN[s_["status"]]}</span><br>'
                    f'<span style="font-size:0.86rem;color:{MUTED}">{demo._esc(s_["detail"])}</span></div>',
                    unsafe_allow_html=True)
        with right:
            st.markdown("**Result**")
            st.markdown(demo.verdict_badge(out["verdict"], "1.05rem"), unsafe_allow_html=True)
            st.markdown(f"**{demo.headline(out)}**")
            st.caption(f"Rule result: {demo.VERDICT_CN[rules_mod.evaluate(text, {**rules_mod.load_rules(), 'persona': DEFAULT_P})['verdict']]}"
                       f"　·　{out['llm_attempts']} model call(s)")
            for q in out["hr_questions"]:
                st.markdown(f"> {q}")
            st.markdown(demo.highlight_html(text, out, LABELS), unsafe_allow_html=True)
        with st.expander("Messages sent to the model"):
            for i, c in enumerate(rec.calls, 1):
                st.markdown(f"**Call {i} · sent** ({'extraction prompt' if i == 1 else 'correction feedback'})")
                st.code(c["sent"][-1600:], language=None)
                st.markdown(f"**Call {i} · model reply**")
                st.json(c["reply"], expanded=False)
