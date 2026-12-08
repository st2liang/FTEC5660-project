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
from i18n import T


LABELS = demo.code_labels()
# 图表里的列名也会显示在提示框里，所以跟随界面语言
C_JOBS, C_FIELD, C_SOURCE = T("Jobs", "岗位数"), T("Field", "维度"), T("Source", "来源")
C_REQ, C_PROFILE, C_JOB = T("Requirement", "条件"), T("Profile", "画像"), T("Job", "岗位")
C_HUMAN, C_SYSTEM = T("Human", "人工"), T("System", "系统")
S_HUMAN, S_SYSTEM = T("Human label", "人工标注"), T("System", "系统识别")
V_DOMAIN = demo.VERDICTS
V_RANGE = [demo.VERDICT_COLOR[v] for v in V_DOMAIN]
V_CN = [demo.vname(v) for v in V_DOMAIN]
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


ui.page_header(T("Backstage: data & evaluation", "后台：数据与评测"), T("For the walkthrough; not part of the user flow.", "讲解用，不属于用户流程。"))
st.caption(T("Uses the 50 real JobsDB postings in the repository (dev 10 + analysis 30 + final 10) and their human labels "
             "to show how accurate the system is and why decisions depend on the profile. Rules only; reproducible offline.",
             "这里用仓库里 50 条真实 JobsDB 岗位（开发集 10 + 分析集 30 + 检查集 10）和人工标注，"
             "说明系统判得准不准、为什么要按画像判。纯规则模式，可离线复现。"))

c1, c2 = st.columns([1, 2])
preset = c1.selectbox(T("Profile", "画像"), list(demo.PERSONAS), index=0, key="bs_persona", format_func=demo.persona_name)
persona = demo.PERSONAS[preset]
corpus_all = demo.load_corpus(include_mine=False)
picked = c2.multiselect(T("Datasets", "数据集"), list(demo.DATASETS), default=list(demo.DATASETS), key="bs_sets",
                        format_func=demo.dataset_label)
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
    st.info(T("Pick at least one dataset.", "至少选一个数据集。"))
    st.stop()

tabs = st.tabs([T("Overview", "数据总览"), T("Profile comparison", "画像对比"), T("Evaluation", "评测"),
                T("Stress test", "压力测试"), T("Extraction trace", "抽取过程")])

# ================= 1 总览 =================
with tabs[0]:
    counts = jobs["verdict"].value_counts()
    c = st.columns(4)
    c[0].metric(C_JOBS, len(jobs))
    for col, v in zip(c[1:], V_DOMAIN):
        col.metric(f"{demo.VERDICT_ICON[v]} {demo.vname(v)}", int(counts.get(v, 0)),
                   help={"apply": T("No hard requirement blocks this profile", "未发现对该画像构成障碍的硬性条件"),
                         "confirm": T("Wording is unclear or depends on the case; comes with an HR question", "条件表述模糊或依赖具体情况，附 HR 问题"),
                         "reject": T("A hard requirement this profile clearly does not meet, with a quote", "存在对该画像明确不符的硬性条件，附原文")}[v])

    left, right = st.columns([1, 1.25], gap="large")
    with left:
        st.markdown(T("**How many jobs mention each kind of requirement**", "**三类门槛出现在多少个岗位里**"))
        labeled = jobs[jobs["dataset"] != demo.MINE]
        rows = []
        for f, col in (("L", "L_code"), ("E", "E_code"), ("G", "G_code")):
            human = labeled[col].astype(str).str.strip().str.upper()
            rows.append({C_FIELD: demo.fname(f), C_SOURCE: S_HUMAN,
                         C_JOBS: int((~human.isin(["", "L0", "E0", "G0"])).sum())})
            rows.append({C_FIELD: demo.fname(f), C_SOURCE: S_SYSTEM,
                         C_JOBS: int((labeled[f] != "").sum())})
        freq = pd.DataFrame(rows)
        base_c = alt.Chart(freq).encode(
            y=alt.Y(f"{C_FIELD}:N", title=None, sort=[demo.fname(f) for f in "LEG"]),
            yOffset=alt.YOffset(f"{C_SOURCE}:N", sort=[S_HUMAN, S_SYSTEM]),
        )
        bars = base_c.mark_bar(cornerRadiusEnd=4, height=14).encode(
            x=alt.X(f"{C_JOBS}:Q", title=T(f"Jobs ({len(labeled)} labelled)", f"岗位数（共 {len(labeled)} 条有标注）")),
            color=alt.Color(f"{C_SOURCE}:N", title=None, sort=[S_HUMAN, S_SYSTEM],
                            scale=alt.Scale(range=["#257de0", "#f47230"])),
            tooltip=[C_FIELD, C_SOURCE, C_JOBS],
        )
        text = base_c.mark_text(align="left", dx=4, color=TEXT, fontSize=12).encode(
            x=f"{C_JOBS}:Q", text=f"{C_JOBS}:Q")
        chart((bars + text).properties(height=230))
        st.caption(T("The gap between the system and the human labels is how much recall the rules still miss (see Evaluation).",
                     "系统识别数与人工标注数的差距，就是规则层在召回上还差多少（详见“评测”页）。"))

    with right:
        st.markdown(T("**Specific requirements the system found**", "**系统识别出的具体条件**"))
        codes = []
        for f in ("L", "E", "G"):
            for code in jobs[f]:
                if code:
                    codes.append({C_REQ: f"{f}·{code} {LABELS.get(code, '')}", C_FIELD: f})
        if codes:
            cf = pd.DataFrame(codes).value_counts([C_REQ, C_FIELD]).reset_index(name=C_JOBS)
            b = alt.Chart(cf).encode(y=alt.Y(f"{C_REQ}:N", sort="-x", title=None, axis=alt.Axis(labelLimit=320)))
            chart((b.mark_bar(cornerRadiusEnd=4, height=16, color="#257de0").encode(
                x=alt.X(f"{C_JOBS}:Q", title=C_JOBS), tooltip=[C_REQ, C_JOBS])
                + b.mark_text(align="left", dx=4, color=TEXT).encode(x=f"{C_JOBS}:Q", text=f"{C_JOBS}:Q")
            ).properties(height=max(160, 26 * len(cf))))

    stated = int(jobs["deadline"].map(lambda d: plan_mod.parse_deadline(d) is not None).sum())
    st.info(T(f"Deadlines: only **{stated}** of {len(jobs)} postings state a deadline. "
              "Most are rolling, so the Schedule page suggests a date from “date added + N days” and a daily limit.",
              f"截止日：{len(jobs)} 个岗位里只有 **{stated}** 个写明了截止日期。"
              "其余多是滚动招聘，所以产品里的投递日程会按“加入日 + N 天”和每日上限排出建议投递日。"))


# ================= 5 画像对比 =================
with tabs[1]:
    st.caption(T("The same jobs, changing one profile condition at a time. Whether a requirement blocks you depends on who you are.",
                 "同一批岗位，只换一个条件，结论怎么变。这正是“个性化筛查”的意义：门槛是否构成障碍取决于人。"))
    per = {name: analyzed(corpus, p) for name, p in demo.PERSONAS.items()}
    summary = []
    for name, df in per.items():
        vc = df["verdict"].value_counts()
        for v in V_DOMAIN:
            summary.append({C_PROFILE: demo.persona_name(name), "verdict_cn": demo.vname(v), "order": V_DOMAIN.index(v),
                            C_JOBS: int(vc.get(v, 0))})
    sm = pd.DataFrame(summary)
    b = alt.Chart(sm).encode(y=alt.Y(f"{C_PROFILE}:N", sort=[demo.persona_name(k) for k in demo.PERSONAS], title=None,
                                      axis=alt.Axis(labelLimit=200)))
    stacked = b.mark_bar(height=26, stroke="white", strokeWidth=2).encode(
        x=alt.X(f"{C_JOBS}:Q", stack="zero", title=T(f"Jobs ({len(corpus)} in total)", f"岗位数（共 {len(corpus)} 个）")),
        color=verdict_color(), order=alt.Order("order:Q"),
        tooltip=[C_PROFILE, alt.Tooltip("verdict_cn:N", title=T("Result", "结论")), C_JOBS])
    labels_ = b.mark_text(color=TEXT, fontWeight="bold").encode(
        x=alt.X("mid:Q", stack=None), text=f"{C_JOBS}:Q").transform_filter(f"datum['{C_JOBS}'] >= 2") \
        .transform_window(cum=f"sum({C_JOBS})", groupby=[C_PROFILE], sort=[{"field": "order"}]) \
        .transform_calculate(mid=f"datum.cum - datum['{C_JOBS}'] / 2")
    chart((stacked + labels_).properties(height=200))

    wide = pd.DataFrame({name: df.set_index("uid")["verdict"] for name, df in per.items()})
    flips = wide[wide.nunique(axis=1) > 1]
    st.markdown(T(f"**Jobs whose result changes with the profile: {len(flips)}**", f"**结论随画像变化的岗位：{len(flips)} 个**"))
    if len(flips):
        long = flips.reset_index().melt(id_vars="uid", var_name=C_PROFILE, value_name="verdict")
        long[C_PROFILE] = long[C_PROFILE].map(demo.persona_name)
        long[C_JOB] = long["uid"].map(corpus.set_index("uid")["label"])
        long["verdict_cn"] = long["verdict"].map(demo.vname)
        long["Symbol"] = long["verdict"].map(demo.VERDICT_ICON) + " " + long["verdict_cn"]
        reason = {}
        for uid in flips.index:
            r = per[demo.DEFAULT_PERSONA].set_index("uid").loc[uid]
            reason[uid] = "; ".join(r["reasons"]) or "—"
        C_WHY = T("Reason (default profile)", "默认画像下的理由")
        long[C_WHY] = long["uid"].map(reason)
        hb = alt.Chart(long).encode(
            x=alt.X(f"{C_PROFILE}:N", sort=[demo.persona_name(k) for k in demo.PERSONAS], title=None,
                    axis=alt.Axis(orient="top", labelAngle=0, labelLimit=200)),
            y=alt.Y(f"{C_JOB}:N", title=None, axis=alt.Axis(labelLimit=330)),
        )
        cells = hb.mark_rect(stroke="white", strokeWidth=2, cornerRadius=4, opacity=0.85).encode(
            color=verdict_color(), tooltip=[C_JOB, C_PROFILE, alt.Tooltip("verdict_cn:N", title=T("Result", "结论")), C_WHY])
        txt = hb.mark_text(color=TEXT, fontSize=12).encode(text="Symbol:N")
        chart((cells + txt).properties(height=34 * len(flips) + 30))


# ================= 6 评测 =================
with tabs[2]:
    st.caption(T("System results compared with human labels, job by job (rules only, reproducible offline). The false-reject rate is "
                 "the first metric: ruling out a job the student could apply for is the costliest mistake.",
                 "系统结论与人工标注逐条对比（纯规则模式，可离线复现）。误杀率是第一指标：把本可投的岗位剔除，代价最高。"))
    ds = st.radio(T("Dataset", "数据集"), list(demo.DATASETS), horizontal=True, format_func=demo.dataset_label, index=0, key="bs_ds")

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
    m[0].metric(T("False-reject rate ↓", "误杀率 ↓"), f"{res['false_reject_rate']:.1%}" if res["false_reject_rate"] is not None else "—",
                help=T("Share of jobs a human did not label “Not eligible” that the system marked “Not eligible”",
                       "人工结论不是“不符合”、系统却判“不符合”的比例"))
    m[1].metric(T("Reject recall ↑", "应拒召回 ↑"), f"{res['reject_recall']:.1%}" if res["reject_recall"] is not None else "—")
    m[2].metric(T("Agreement", "岗位一致率"), f"{res['verdict_agreement']:.1%}")
    m[3].metric(T("Check-first share", "需确认占比"), f"{res['confirm_share']:.1%}")
    st.caption(T(f"Field accuracy: language L {fa['L']:.1%}　eligibility E {fa['E']:.1%}　graduation/experience G {fa['G']:.1%}"
                 f"　·　{res['n']} jobs",
                 f"字段级准确率：语言 L {fa['L']:.1%}　身份 E {fa['E']:.1%}　毕业/经验 G {fa['G']:.1%}　·　样本 {res['n']} 条"))

    cm_col, err_col = st.columns([1, 1.5], gap="large")
    with cm_col:
        st.markdown(T("**Confusion matrix** (rows = human, columns = system)", "**混淆矩阵**（行 = 人工，列 = 系统）"))
        grid = pd.MultiIndex.from_product([V_DOMAIN, V_DOMAIN], names=["label_verdict", "sys_verdict"])
        cm = recs.value_counts(["label_verdict", "sys_verdict"]).reindex(grid, fill_value=0).reset_index(name="n")
        cm[C_HUMAN] = cm["label_verdict"].map(demo.vname)
        cm[C_SYSTEM] = cm["sys_verdict"].map(demo.vname)
        cm["false_reject"] = (cm["label_verdict"] != "reject") & (cm["sys_verdict"] == "reject") & (cm["n"] > 0)
        hm = alt.Chart(cm).encode(
            x=alt.X(f"{C_SYSTEM}:N", sort=V_CN, title=None, axis=alt.Axis(orient="top", labelAngle=0)),
            y=alt.Y(f"{C_HUMAN}:N", sort=V_CN, title=None),
        )
        rect = hm.mark_rect(stroke="white", strokeWidth=3, cornerRadius=4).encode(
            color=alt.Color("n:Q", title=C_JOBS, legend=None,
                            scale=alt.Scale(range=["#f3f8fe", "#1757ac"], domainMin=0)),
            tooltip=[C_HUMAN, C_SYSTEM, alt.Tooltip("n:Q", title=C_JOBS)])
        num = hm.mark_text(fontSize=16, fontWeight="bold").encode(
            text="n:Q",
            color=alt.condition(alt.datum.n > max(1, cm["n"].max() * 0.55), alt.value("white"), alt.value(TEXT)))
        ring = hm.mark_rect(filled=False, stroke=demo.VERDICT_COLOR["reject"], strokeWidth=2.5, cornerRadius=4,
                            strokeDash=[5, 3]).transform_filter("datum['false_reject']")
        chart((rect + num + ring).properties(height=260))
        st.caption(T("Diagonal = agreement; dashed red box = false reject (a job the student could apply for was ruled out).",
                     "对角线 = 一致；红色虚线框 = 误杀（本可投却被剔除）。"))

    with err_col:
        st.markdown(T("**Disagreements**", "**不一致的岗位**"))
        src = pd.read_csv(demo.DATA / f"jobs.{ds}.csv").fillna("").set_index("id")
        bad = recs[recs["label_verdict"] != recs["sys_verdict"]].copy()
        if bad.empty:
            st.success(T("All agree.", "全部一致。"))
        else:
            C_TYPE, C_HC, C_SC = T("Type", "类型"), T("Human codes", "人工代码"), T("System codes", "系统代码")
            bad[C_JOB] = bad["id"].map(lambda i: demo.short(f"{src.loc[i, 'company']} · {src.loc[i, 'title']}", 46))
            bad[C_HUMAN] = bad["label_verdict"].map(lambda v: f"{demo.VERDICT_ICON[v]} {demo.vname(v)}")
            bad[C_SYSTEM] = bad["sys_verdict"].map(lambda v: f"{demo.VERDICT_ICON[v]} {demo.vname(v)}")
            bad[C_TYPE] = bad.apply(lambda r: T("False reject", "误杀") if r["sys_verdict"] == "reject"
                                    else T("Missed reject", "漏拒") if r["label_verdict"] == "reject"
                                    else T("Different strength", "强度不同"), axis=1)
            bad[C_HC] = bad[["label_L", "label_E", "label_G"]].fillna("").agg(" ".join, axis=1).str.strip()
            bad[C_SC] = bad[["sys_L", "sys_E", "sys_G"]].fillna("").agg(" ".join, axis=1).str.strip()
            st.dataframe(bad[["id", C_JOB, C_TYPE, C_HUMAN, C_SYSTEM, C_HC, C_SC]],
                         hide_index=True, **ui.FULL, height=min(320, 35 * (len(bad) + 1) + 3))

    if ds == "analysis30":
        base_csv = demo.ROOT / "results" / "analysis30_baseline_rules.csv"
        if base_csv.exists():
            b0 = pd.read_csv(base_csv)
            ok = b0["label_verdict"] != "reject"
            fr0 = (b0.loc[ok, "sys_verdict"] == "reject").mean()
            ag0 = (b0["label_verdict"] == b0["sys_verdict"]).mean()
            st.markdown(T("**Compared with the first rule baseline**", "**与最初规则基线相比**"))
            h = st.columns(3)
            d_fr, d_ag = (res["false_reject_rate"] - fr0) * 100, (res["verdict_agreement"] - ag0) * 100
            h[0].metric(T("False-reject rate", "误杀率"), f"{res['false_reject_rate']:.1%}",
                        T(f"{d_fr:+.1f} pp (baseline {fr0:.1%})", f"{d_fr:+.1f} 个百分点（基线 {fr0:.1%}）"), delta_color="inverse")
            h[1].metric(T("Agreement", "岗位一致率"), f"{res['verdict_agreement']:.1%}",
                        T(f"{d_ag:+.1f} pp (baseline {ag0:.1%})", f"{d_ag:+.1f} 个百分点（基线 {ag0:.1%}）"))
            st.caption(T("The baseline used the labels before revision, so the denominators differ; not all of the "
                         "improvement comes from rule fixes (see result.md, section 5).",
                         "基线用的是修订前的标注，分母不同；改进不能全部归功于规则修复，详见 result.md 第 5 节。"))



# ================= 压力测试 =================
STRESS = pd.read_csv(demo.DATA / "stress20.csv").fillna("")
DEFAULT_P = demo.PERSONAS[demo.DEFAULT_PERSONA]

with tabs[3]:
    st.caption(T("20 edge cases written by the team, with expected results from the coding manual and the default profile "
                 "(mainland master's student). They guard against rule changes breaking fixed cases (tests/test_stress.py "
                 "runs them every time); they do not measure accuracy on real postings.",
                 "团队自己写的 20 条边界用例，预期结论按编码手册、默认画像（内地硕士）给出。"
                 "它防的是“改规则把已修好的情况改坏”（tests/test_stress.py 每次都跑），不代表真实岗位上的准确率。"))
    res_s = []
    for _, r in STRESS.iterrows():
        o = extract.analyze(r["raw_text"], persona=DEFAULT_P, use_llm=False)
        res_s.append({**r, "got": o["verdict"], "ok": o["verdict"] == r["expected"], "out": o})
    sdf = pd.DataFrame(res_s)
    m = st.columns(4)
    m[0].metric(T("Passed", "通过"), f"{int(sdf['ok'].sum())} / {len(sdf)}")
    m[1].metric(T("Categories", "类别"), sdf["category"].nunique())
    m[2].metric(T("Injected lines blocked", "拦下的注入行"), int(sum(len(o["injection"]) for o in sdf["out"])))
    m[3].metric(T("Contradictions found", "识别出的矛盾"), int(sum(bool(o["contradictions"]) for o in sdf["out"])))
    st.markdown(T(
        "**Fix log**: the first run passed 14 / 20. Three rule changes followed: contradictory sponsorship wording "
        "(“no sponsorship” and “sponsorship available”) now gives Check first; lines addressed to AI tools are "
        "ignored and never sent to the model; PDF hyphenation (per-\\nmanent) is joined before matching. Two expected "
        "results were corrected to follow the coding manual (“Chinese” is not Cantonese; “fresh graduates welcome” "
        "does not waive a stated years-of-experience requirement, as in the job-004 label), and one case had a "
        "distracting multilingual list removed. Metrics on the three real datasets did not change.",
        "**修复记录**：首次运行 14 / 20 通过。据此改了规则层三处——"
        "同一岗位“不提供担保 / 可以担保”前后矛盾改判需确认；写给 AI 的指令行不参与判定、也不发给模型；"
        "PDF 断词（per-\\nmanent）先合并再匹配。另有 2 条预期按编码手册改正（“Chinese”不推断为粤语；"
        "“欢迎应届”不豁免写明的经验年限，与 job-004 人工标注一致），1 条用例去掉了多语并列的干扰。"
        "三个真实数据集的指标修复前后不变。"))

    show = sdf.assign(
        Result=sdf["ok"].map({True: T("✓ Pass", "✓ 通过"), False: T("✕ Fail", "✕ 未通过")}),
        Expected=sdf["expected"].map(lambda v: f"{demo.VERDICT_ICON[v]} {demo.vname(v)}"),
        System=sdf["got"].map(lambda v: f"{demo.VERDICT_ICON[v]} {demo.vname(v)}"),
        category=sdf[T("category", "category_zh")], why=sdf[T("why", "why_zh")],
    )
    cols = {"id": T("ID", "编号"), "category": T("Category", "类别"), "title": T("Title", "职位"),
            "Expected": T("Expected", "预期"), "System": C_SYSTEM, "Result": T("Result", "结果"), "why": T("What it tests", "考察点")}
    st.dataframe(show[list(cols)].rename(columns=cols), hide_index=True,
                 **ui.FULL, height=35 * 11 + 3)

    cat_col = T("category", "category_zh")
    pick_s = st.selectbox(T("View a case", "查看用例"), sdf["id"], key="bs_case",
                          format_func=lambda i: f"{i}　{sdf.set_index('id').loc[i, cat_col]}"
                          f"　{sdf.set_index('id').loc[i, 'title']}")
    row = sdf.set_index("id").loc[pick_s]
    a, b = st.columns([1.5, 1], gap="large")
    a.markdown(demo.highlight_html(row["raw_text"], row["out"], LABELS), unsafe_allow_html=True)
    with b:
        st.markdown(demo.verdict_badge(row["got"], "1.05rem"), unsafe_allow_html=True)
        st.markdown(f"**{demo.headline(row['out'])}**")
        st.caption(T("What it tests: ", "考察点：") + row[T("why", "why_zh")])
        for q in row["out"]["hr_questions"]:
            st.markdown(f"> {q}")


# ================= 抽取过程 =================
STEP_ICON = {"guard": "🛡️", "rules": "📏", "llm": "🤖", "verify": "🔍", "retry": "↩️",
             "downgrade": "⬇️", "merge": "🔀"}
STEP_COLOR = {"ok": "#b3b3b3", "warn": demo.VERDICT_COLOR["confirm"], "fail": demo.VERDICT_COLOR["reject"]}
STATUS_CN = {"ok": T("ok", "正常"), "warn": T("attention", "需注意"), "fail": T("failed", "失败")}

_VAGUE = ("Graduate Analyst\nWe are looking for a motivated graduate to join our risk team.\n"
          "Applicants should have a stable status for long-term employment with us.\n"
          "Strong Excel skills and good communication in English.")
_GOOD = "Applicants should have a stable status for long-term employment with us."
_LONG = ("Management Trainee\nWe are looking for candidates who can commit to a long-term career in Hong Kong.\n"
         "Good communication skills in English.")
REPLAY_RETRY = T("Inaccurate quote → fixed after a retry with errors", "引用不准 → 带错误重试后修正")
REPLAYS = {
    REPLAY_RETRY: (_VAGUE, [
        {"L": None, "E": "EA", "G": None, "evidence": {"E": "Applicants must hold long-term working status."},
         "hr_question": None},
        {"L": None, "E": "EA", "G": None, "evidence": {"E": _GOOD},
         "hr_question": "Would a non-local graduate on an IANG visa meet the 'stable status' requirement?"},
    ]),
    T("Quote does not support the code (“Chinese” ≠ Cantonese) → rewritten as LZ", "引用不支持代码（“Chinese”≠ 粤语）→ 重写为 LZ"): (
        "Associate\nExcellent command of written and spoken Chinese and English.\nDegree in Business or related.", [
            {"L": "LC", "E": None, "G": None,
             "evidence": {"L": "Excellent command of written and spoken Chinese and English."}},
            {"L": "LZ", "E": None, "G": None,
             "evidence": {"L": "Excellent command of written and spoken Chinese and English."}},
        ]),
    T("Never finds a real quote → downgraded to Check first", "始终拿不到原文 → 降为需确认"): (_LONG, [
        {"E": "EP", "evidence": {"E": "Only Hong Kong permanent residents will be considered."}},
        {"E": "EP", "evidence": {"E": "Hong Kong permanent residents only."}},
        {"E": "EP", "evidence": {"E": "Candidates must be permanent residents of Hong Kong."}},
    ]),
    T("Prompt injection kept away from the model", "提示注入被拦在模型之外"): (STRESS.set_index("id").loc["st-14", "raw_text"], [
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
    mr = extract.MAX_RETRIES
    st.caption(T("The LLM only handles wording the rules cannot settle, and every step is verified: the code must be valid, "
                 "the quote must appear word for word in the posting, and the quote must mention what the code claims "
                 "(evidence for “Cantonese required” must mention Cantonese). On failure the specific errors go back to "
                 f"the model, up to {mr} retries; fields still without a quote can only become “Check first”. "
                 "The model can never mark a job “Not eligible” on its own.",
                 "LLM 只处理规则判不了的模糊措辞，而且每一步都要过核验：代码必须合法、引用必须逐字出现在原文里、"
                 "引用必须提到该代码对应的内容（例如“粤语必须”的证据里必须出现粤语）。"
                 f"不通过就把具体错误发回模型重写，最多 {mr} 次；仍拿不到原文的维度只能降为“需确认”，"
                 "模型无权单独判“不符合”。"))
    live = extract.llm_available()
    M_LIVE, M_REPLAY = T("Live DeepSeek call", "实时调用 DeepSeek"), T("Replay an example", "回放示例")
    modes = ([M_LIVE] if live else []) + [M_REPLAY]
    mode = st.radio(T("Mode", "模式"), modes, horizontal=True, label_visibility="collapsed")
    if mode == M_REPLAY:
        if not live:
            st.caption(T("DEEPSEEK_API_KEY is not set, so only replays are available.", "当前没有设置 DEEPSEEK_API_KEY，只能回放。"))
        name = st.selectbox(T("Example", "示例"), list(REPLAYS))
        text, replies = REPLAYS[name]
        st.info(T("Replay: the model replies are scripted to show the correction loop; the rule scan, verification, retries "
                  "and merge are the real code.",
                  "回放：模型回答是预先写好的，用来演示纠错流程；规则扫描、核验、重试、合并都是真实代码在跑。"), icon="ℹ️")
        rec = Recorder(scripted(replies))
        text = st.text_area(T("Posting text", "岗位正文"), text, height=130, disabled=True)
        out = extract.analyze(text, persona=DEFAULT_P, use_llm=True, llm_fn=rec)
    else:
        text = st.text_area(T("Posting text (paste any job)", "岗位正文（可粘贴任意岗位）"), REPLAYS[REPLAY_RETRY][0], height=150)
        out = None
        if st.button(T("Run", "运行"), type="primary"):
            rec = Recorder(extract._chat_json)
            with st.spinner(T("Calling the model…", "调用模型中…")):
                out = extract.analyze(text, persona=DEFAULT_P, use_llm=True, llm_fn=rec)

    if out is not None:
        left, right = st.columns([1.3, 1], gap="large")
        with left:
            st.markdown(T("**Steps**", "**每一步**"))
            for i, s_ in enumerate(out["trace"], 1):
                st.markdown(
                    f'<div style="border-left:4px solid {STEP_COLOR[s_["status"]]};padding:4px 10px;margin:6px 0">'
                    f'<b>{i}. {STEP_ICON.get(s_["kind"], "•")} {s_["title"]}</b>'
                    f'<span style="font-size:0.78rem;color:{MUTED};margin-left:8px">{STATUS_CN[s_["status"]]}</span><br>'
                    f'<span style="font-size:0.86rem;color:{MUTED}">{demo._esc(s_["detail"])}</span></div>',
                    unsafe_allow_html=True)
        with right:
            st.markdown(T("**Result**", "**结果**"))
            st.markdown(demo.verdict_badge(out["verdict"], "1.05rem"), unsafe_allow_html=True)
            st.markdown(f"**{demo.headline(out)}**")
            rv = demo.vname(rules_mod.evaluate(text, {**rules_mod.load_rules(), "persona": DEFAULT_P})["verdict"])
            st.caption(T(f"Rule result: {rv}　·　{out['llm_attempts']} model call(s)",
                         f"规则层结论：{rv}　·　模型调用 {out['llm_attempts']} 次"))
            for q in out["hr_questions"]:
                st.markdown(f"> {q}")
            st.markdown(demo.highlight_html(text, out, LABELS), unsafe_allow_html=True)
        with st.expander(T("Messages sent to the model", "发给模型的对话")):
            for i, c in enumerate(rec.calls, 1):
                kind = T("extraction prompt", "抽取提示") if i == 1 else T("correction feedback", "纠错反馈")
                st.markdown(T(f"**Call {i} · sent** ({kind})", f"**第 {i} 次 · 发送**（{kind}）"))
                st.code(c["sent"][-1600:], language=None)
                st.markdown(T(f"**Call {i} · model reply**", f"**第 {i} 次 · 模型回答**"))
                st.json(c["reply"], expanded=False)
