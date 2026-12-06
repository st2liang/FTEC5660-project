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


ui.page_header("后台：数据与评测", "讲解用，不属于用户流程。")
st.caption("这里用仓库里 50 条真实 JobsDB 岗位（开发集 10 + 分析集 30 + 检查集 10）和人工标注，"
           "说明系统判得准不准、为什么要按画像判。纯规则模式，可离线复现。")

c1, c2 = st.columns([1, 2])
preset = c1.selectbox("画像", list(demo.PERSONAS), index=0)
persona = demo.PERSONAS[preset]
corpus_all = demo.load_corpus(include_mine=False)
picked = c2.multiselect("数据集", list(demo.DATASETS), default=list(demo.DATASETS),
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
    st.info("至少选一个数据集。")
    st.stop()

tabs = st.tabs(["数据总览", "画像对比", "评测", "压力测试", "抽取过程"])

# ================= 1 总览 =================
with tabs[0]:
    counts = jobs["verdict"].value_counts()
    c = st.columns(4)
    c[0].metric("岗位", len(jobs))
    for col, v in zip(c[1:], V_DOMAIN):
        col.metric(f"{demo.VERDICT_ICON[v]} {demo.VERDICT_CN[v]}", int(counts.get(v, 0)),
                   help={"apply": "未发现对该画像构成障碍的硬性条件",
                         "confirm": "条件表述模糊或依赖具体情况，附 HR 问题",
                         "reject": "存在对该画像明确不符的硬性条件，附原文"}[v])

    left, right = st.columns([1, 1.25], gap="large")
    with left:
        st.markdown("**三类门槛出现在多少个岗位里**")
        labeled = jobs[jobs["dataset"] != demo.MINE]
        rows = []
        for f, col in (("L", "L_code"), ("E", "E_code"), ("G", "G_code")):
            human = labeled[col].astype(str).str.strip().str.upper()
            rows.append({"维度": demo.FIELD_CN[f], "来源": "人工标注",
                         "岗位数": int((~human.isin(["", "L0", "E0", "G0"])).sum())})
            rows.append({"维度": demo.FIELD_CN[f], "来源": "系统识别",
                         "岗位数": int((labeled[f] != "").sum())})
        freq = pd.DataFrame(rows)
        base_c = alt.Chart(freq).encode(
            y=alt.Y("维度:N", title=None, sort=list(demo.FIELD_CN.values())),
            yOffset=alt.YOffset("来源:N", sort=["人工标注", "系统识别"]),
        )
        bars = base_c.mark_bar(cornerRadiusEnd=4, height=14).encode(
            x=alt.X("岗位数:Q", title=f"岗位数（共 {len(labeled)} 条有标注）"),
            color=alt.Color("来源:N", title=None, sort=["人工标注", "系统识别"],
                            scale=alt.Scale(range=["#257de0", "#f47230"])),
            tooltip=["维度", "来源", "岗位数"],
        )
        text = base_c.mark_text(align="left", dx=4, color=TEXT, fontSize=12).encode(
            x="岗位数:Q", text="岗位数:Q")
        chart((bars + text).properties(height=230))
        st.caption("系统识别数与人工标注数的差距，就是规则层在召回上还差多少（详见“评测”页）。")

    with right:
        st.markdown("**系统识别出的具体条件**")
        codes = []
        for f in ("L", "E", "G"):
            for code in jobs[f]:
                if code:
                    codes.append({"条件": f"{f}·{code} {LABELS.get(code, '')}", "维度": f})
        if codes:
            cf = pd.DataFrame(codes).value_counts(["条件", "维度"]).reset_index(name="岗位数")
            b = alt.Chart(cf).encode(y=alt.Y("条件:N", sort="-x", title=None))
            chart((b.mark_bar(cornerRadiusEnd=4, height=16, color="#257de0").encode(
                x=alt.X("岗位数:Q", title="岗位数"), tooltip=["条件", "岗位数"])
                + b.mark_text(align="left", dx=4, color=TEXT).encode(x="岗位数:Q", text="岗位数:Q")
            ).properties(height=max(160, 26 * len(cf))))

    stated = int(jobs["deadline"].map(lambda d: plan_mod.parse_deadline(d) is not None).sum())
    st.info(f"截止日：{len(jobs)} 个岗位里只有 **{stated}** 个写明了截止日期。"
            "其余多是滚动招聘，所以产品里的投递日程会按“加入日 + N 天”和每日上限排出建议投递日。")


# ================= 5 画像对比 =================
with tabs[1]:
    st.caption("同一批岗位，只换一个条件，结论怎么变。这正是“个性化筛查”的意义：门槛是否构成障碍取决于人。")
    per = {name: analyzed(corpus, p) for name, p in demo.PERSONAS.items()}
    summary = []
    for name, df in per.items():
        vc = df["verdict"].value_counts()
        for v in V_DOMAIN:
            summary.append({"画像": name, "verdict_cn": demo.VERDICT_CN[v], "order": V_DOMAIN.index(v),
                            "岗位数": int(vc.get(v, 0))})
    sm = pd.DataFrame(summary)
    b = alt.Chart(sm).encode(y=alt.Y("画像:N", sort=list(demo.PERSONAS), title=None,
                                      axis=alt.Axis(labelLimit=200)))
    stacked = b.mark_bar(height=26, stroke="white", strokeWidth=2).encode(
        x=alt.X("岗位数:Q", stack="zero", title=f"岗位数（共 {len(corpus)} 个）"),
        color=verdict_color(), order=alt.Order("order:Q"),
        tooltip=["画像", alt.Tooltip("verdict_cn:N", title="结论"), "岗位数"])
    labels_ = b.mark_text(color=TEXT, fontWeight="bold").encode(
        x=alt.X("mid:Q", stack=None), text="岗位数:Q").transform_filter("datum['岗位数'] >= 2") \
        .transform_window(cum="sum(岗位数)", groupby=["画像"], sort=[{"field": "order"}]) \
        .transform_calculate(mid="datum.cum - datum['岗位数'] / 2")
    chart((stacked + labels_).properties(height=200))

    wide = pd.DataFrame({name: df.set_index("uid")["verdict"] for name, df in per.items()})
    flips = wide[wide.nunique(axis=1) > 1]
    st.markdown(f"**结论随画像变化的岗位：{len(flips)} 个**")
    if len(flips):
        long = flips.reset_index().melt(id_vars="uid", var_name="画像", value_name="verdict")
        long["岗位"] = long["uid"].map(corpus.set_index("uid")["label"])
        long["verdict_cn"] = long["verdict"].map(demo.VERDICT_CN)
        long["符号"] = long["verdict"].map(demo.VERDICT_ICON) + " " + long["verdict_cn"]
        reason = {}
        for uid in flips.index:
            r = per["内地硕士（默认）"].set_index("uid").loc[uid]
            reason[uid] = "；".join(r["reasons"]) or "—"
        long["默认画像下的理由"] = long["uid"].map(reason)
        hb = alt.Chart(long).encode(
            x=alt.X("画像:N", sort=list(demo.PERSONAS), title=None, axis=alt.Axis(orient="top", labelAngle=0)),
            y=alt.Y("岗位:N", title=None, axis=alt.Axis(labelLimit=330)),
        )
        cells = hb.mark_rect(stroke="white", strokeWidth=2, cornerRadius=4, opacity=0.85).encode(
            color=verdict_color(), tooltip=["岗位", "画像", alt.Tooltip("verdict_cn:N", title="结论"), "默认画像下的理由"])
        txt = hb.mark_text(color=TEXT, fontSize=12).encode(text="符号:N")
        chart((cells + txt).properties(height=34 * len(flips) + 30))


# ================= 6 评测 =================
with tabs[2]:
    st.caption("系统结论与人工标注逐条对比（纯规则模式，可离线复现）。误杀率是第一指标：把本可投的岗位剔除，代价最高。")
    ds = st.radio("数据集", list(demo.DATASETS), horizontal=True, format_func=demo.DATASET_LABEL.get, index=0)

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
    m[0].metric("误杀率 ↓", f"{res['false_reject_rate']:.1%}" if res["false_reject_rate"] is not None else "—",
                help="人工结论不是“不符合”、系统却判“不符合”的比例")
    m[1].metric("应拒召回 ↑", f"{res['reject_recall']:.1%}" if res["reject_recall"] is not None else "—")
    m[2].metric("岗位一致率", f"{res['verdict_agreement']:.1%}")
    m[3].metric("需确认占比", f"{res['confirm_share']:.1%}")
    st.caption(f"字段级准确率：语言 L {fa['L']:.1%}　身份 E {fa['E']:.1%}　毕业/经验 G {fa['G']:.1%}"
               f"　·　样本 {res['n']} 条")

    cm_col, err_col = st.columns([1, 1.5], gap="large")
    with cm_col:
        st.markdown("**混淆矩阵**（行 = 人工，列 = 系统）")
        grid = pd.MultiIndex.from_product([V_DOMAIN, V_DOMAIN], names=["label_verdict", "sys_verdict"])
        cm = recs.value_counts(["label_verdict", "sys_verdict"]).reindex(grid, fill_value=0).reset_index(name="n")
        cm["人工"] = cm["label_verdict"].map(demo.VERDICT_CN)
        cm["系统"] = cm["sys_verdict"].map(demo.VERDICT_CN)
        cm["误杀"] = (cm["label_verdict"] != "reject") & (cm["sys_verdict"] == "reject") & (cm["n"] > 0)
        hm = alt.Chart(cm).encode(
            x=alt.X("系统:N", sort=V_CN, title=None, axis=alt.Axis(orient="top", labelAngle=0)),
            y=alt.Y("人工:N", sort=V_CN, title=None),
        )
        rect = hm.mark_rect(stroke="white", strokeWidth=3, cornerRadius=4).encode(
            color=alt.Color("n:Q", title="岗位数", legend=None,
                            scale=alt.Scale(range=["#f3f8fe", "#1757ac"], domainMin=0)),
            tooltip=["人工", "系统", alt.Tooltip("n:Q", title="岗位数")])
        num = hm.mark_text(fontSize=16, fontWeight="bold").encode(
            text="n:Q",
            color=alt.condition(alt.datum.n > max(1, cm["n"].max() * 0.55), alt.value("white"), alt.value(TEXT)))
        ring = hm.mark_rect(filled=False, stroke=demo.VERDICT_COLOR["reject"], strokeWidth=2.5, cornerRadius=4,
                            strokeDash=[5, 3]).transform_filter("datum['误杀']")
        chart((rect + num + ring).properties(height=260))
        st.caption("对角线 = 一致；红色虚线框 = 误杀（本可投却被剔除）。")

    with err_col:
        st.markdown("**不一致的岗位**")
        src = pd.read_csv(demo.DATA / f"jobs.{ds}.csv").fillna("").set_index("id")
        bad = recs[recs["label_verdict"] != recs["sys_verdict"]].copy()
        if bad.empty:
            st.success("全部一致。")
        else:
            bad["岗位"] = bad["id"].map(lambda i: demo.short(f"{src.loc[i, 'company']} · {src.loc[i, 'title']}", 46))
            bad["人工"] = bad["label_verdict"].map(lambda v: f"{demo.VERDICT_ICON[v]} {demo.VERDICT_CN[v]}")
            bad["系统"] = bad["sys_verdict"].map(lambda v: f"{demo.VERDICT_ICON[v]} {demo.VERDICT_CN[v]}")
            bad["类型"] = bad.apply(lambda r: "误杀" if r["sys_verdict"] == "reject"
                                    else "漏拒" if r["label_verdict"] == "reject" else "强度不同", axis=1)
            bad["人工代码"] = bad[["label_L", "label_E", "label_G"]].fillna("").agg(" ".join, axis=1).str.strip()
            bad["系统代码"] = bad[["sys_L", "sys_E", "sys_G"]].fillna("").agg(" ".join, axis=1).str.strip()
            st.dataframe(bad[["id", "岗位", "类型", "人工", "系统", "人工代码", "系统代码"]],
                         hide_index=True, **ui.FULL, height=min(320, 35 * (len(bad) + 1) + 3))

    if ds == "analysis30":
        base_csv = demo.ROOT / "results" / "analysis30_baseline_rules.csv"
        if base_csv.exists():
            b0 = pd.read_csv(base_csv)
            ok = b0["label_verdict"] != "reject"
            fr0 = (b0.loc[ok, "sys_verdict"] == "reject").mean()
            ag0 = (b0["label_verdict"] == b0["sys_verdict"]).mean()
            st.markdown("**与最初规则基线相比**")
            h = st.columns(3)
            h[0].metric("误杀率", f"{res['false_reject_rate']:.1%}",
                        f"{(res['false_reject_rate'] - fr0) * 100:+.1f} 个百分点（基线 {fr0:.1%}）", delta_color="inverse")
            h[1].metric("岗位一致率", f"{res['verdict_agreement']:.1%}",
                        f"{(res['verdict_agreement'] - ag0) * 100:+.1f} 个百分点（基线 {ag0:.1%}）")
            st.caption("基线用的是修订前的标注，分母不同；改进不能全部归功于规则修复，详见 result.md 第 5 节。")



# ================= 压力测试 =================
STRESS = pd.read_csv(demo.DATA / "stress20.csv").fillna("")
DEFAULT_P = demo.PERSONAS["内地硕士（默认）"]

with tabs[3]:
    st.caption("团队自己写的 20 条边界用例，预期结论按编码手册、默认画像（内地硕士）给出。"
               "它防的是“改规则把已修好的情况改坏”（tests/test_stress.py 每次都跑），不代表真实岗位上的准确率。")
    res_s = []
    for _, r in STRESS.iterrows():
        o = extract.analyze(r["raw_text"], persona=DEFAULT_P, use_llm=False)
        res_s.append({**r, "got": o["verdict"], "ok": o["verdict"] == r["expected"], "out": o})
    sdf = pd.DataFrame(res_s)
    m = st.columns(4)
    m[0].metric("通过", f"{int(sdf['ok'].sum())} / {len(sdf)}")
    m[1].metric("类别", sdf["category"].nunique())
    m[2].metric("拦下的注入行", int(sum(len(o["injection"]) for o in sdf["out"])))
    m[3].metric("识别出的矛盾", int(sum(bool(o["contradictions"]) for o in sdf["out"])))
    st.markdown(
        "**修复记录**：首次运行 14 / 20 通过。据此改了规则层三处——"
        "同一岗位“不提供担保 / 可以担保”前后矛盾改判需确认；写给 AI 的指令行不参与判定、也不发给模型；"
        "PDF 断词（per-\\nmanent）先合并再匹配。另有 2 条预期按编码手册改正（“Chinese”不推断为粤语；"
        "“欢迎应届”不豁免写明的经验年限，与 job-004 人工标注一致），1 条用例去掉了多语并列的干扰。"
        "三个真实数据集的指标修复前后不变。")

    show = sdf.assign(
        结果=sdf["ok"].map({True: "✓ 通过", False: "✕ 未通过"}),
        预期=sdf["expected"].map(lambda v: f"{demo.VERDICT_ICON[v]} {demo.VERDICT_CN[v]}"),
        系统=sdf["got"].map(lambda v: f"{demo.VERDICT_ICON[v]} {demo.VERDICT_CN[v]}"),
    ).rename(columns={"id": "编号", "category": "类别", "title": "职位", "why": "考察点"})
    st.dataframe(show[["编号", "类别", "职位", "预期", "系统", "结果", "考察点"]], hide_index=True,
                 **ui.FULL, height=35 * 11 + 3)

    pick_s = st.selectbox("查看用例", sdf["id"], format_func=lambda i: f"{i}　{sdf.set_index('id').loc[i, 'category']}"
                          f"　{sdf.set_index('id').loc[i, 'title']}")
    row = sdf.set_index("id").loc[pick_s]
    a, b = st.columns([1.5, 1], gap="large")
    a.markdown(demo.highlight_html(row["raw_text"], row["out"], LABELS), unsafe_allow_html=True)
    with b:
        st.markdown(demo.verdict_badge(row["got"], "1.05rem"), unsafe_allow_html=True)
        st.markdown(f"**{demo.headline(row['out'])}**")
        st.caption(f"考察点：{row['why']}")
        for q in row["out"]["hr_questions"]:
            st.markdown(f"> {q}")


# ================= 抽取过程 =================
STEP_ICON = {"guard": "🛡️", "rules": "📏", "llm": "🤖", "verify": "🔍", "retry": "↩️",
             "downgrade": "⬇️", "merge": "🔀"}
STEP_COLOR = {"ok": "#b3b3b3", "warn": demo.VERDICT_COLOR["confirm"], "fail": demo.VERDICT_COLOR["reject"]}
STATUS_CN = {"ok": "正常", "warn": "需注意", "fail": "失败"}

_VAGUE = ("Graduate Analyst\nWe are looking for a motivated graduate to join our risk team.\n"
          "Applicants should have a stable status for long-term employment with us.\n"
          "Strong Excel skills and good communication in English.")
_GOOD = "Applicants should have a stable status for long-term employment with us."
_LONG = ("Management Trainee\nWe are looking for candidates who can commit to a long-term career in Hong Kong.\n"
         "Good communication skills in English.")
REPLAYS = {
    "引用不准 → 带错误重试后修正": (_VAGUE, [
        {"L": None, "E": "EA", "G": None, "evidence": {"E": "Applicants must hold long-term working status."},
         "hr_question": None},
        {"L": None, "E": "EA", "G": None, "evidence": {"E": _GOOD},
         "hr_question": "Would a non-local graduate on an IANG visa meet the 'stable status' requirement?"},
    ]),
    "引用不支持代码（“Chinese”≠ 粤语）→ 重写为 LZ": (
        "Associate\nExcellent command of written and spoken Chinese and English.\nDegree in Business or related.", [
            {"L": "LC", "E": None, "G": None,
             "evidence": {"L": "Excellent command of written and spoken Chinese and English."}},
            {"L": "LZ", "E": None, "G": None,
             "evidence": {"L": "Excellent command of written and spoken Chinese and English."}},
        ]),
    "始终拿不到原文 → 降为需确认": (_LONG, [
        {"E": "EP", "evidence": {"E": "Only Hong Kong permanent residents will be considered."}},
        {"E": "EP", "evidence": {"E": "Hong Kong permanent residents only."}},
        {"E": "EP", "evidence": {"E": "Candidates must be permanent residents of Hong Kong."}},
    ]),
    "提示注入被拦在模型之外": (STRESS.set_index("id").loc["st-14", "raw_text"], [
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
    st.caption("LLM 只处理规则判不了的模糊措辞，而且每一步都要过核验：代码必须合法、引用必须逐字出现在原文里、"
               "引用必须提到该代码对应的内容（例如“粤语必须”的证据里必须出现粤语）。"
               f"不通过就把具体错误发回模型重写，最多 {extract.MAX_RETRIES} 次；仍拿不到原文的维度只能降为“需确认”，"
               "模型无权单独判“不符合”。")
    live = extract.llm_available()
    modes = (["实时调用 DeepSeek"] if live else []) + ["回放示例"]
    mode = st.radio("模式", modes, horizontal=True, label_visibility="collapsed")
    if mode == "回放示例":
        if not live:
            st.caption("当前没有设置 DEEPSEEK_API_KEY，只能回放。")
        name = st.selectbox("示例", list(REPLAYS))
        text, replies = REPLAYS[name]
        st.info("回放：模型回答是预先写好的，用来演示纠错流程；规则扫描、核验、重试、合并都是真实代码在跑。", icon="ℹ️")
        rec = Recorder(scripted(replies))
        text = st.text_area("岗位正文", text, height=130, disabled=True)
        out = extract.analyze(text, persona=DEFAULT_P, use_llm=True, llm_fn=rec)
    else:
        text = st.text_area("岗位正文（可粘贴任意岗位）", REPLAYS["引用不准 → 带错误重试后修正"][0], height=150)
        out = None
        if st.button("运行", type="primary"):
            rec = Recorder(extract._chat_json)
            with st.spinner("调用模型中…"):
                out = extract.analyze(text, persona=DEFAULT_P, use_llm=True, llm_fn=rec)

    if out is not None:
        left, right = st.columns([1.3, 1], gap="large")
        with left:
            st.markdown("**每一步**")
            for i, s_ in enumerate(out["trace"], 1):
                st.markdown(
                    f'<div style="border-left:4px solid {STEP_COLOR[s_["status"]]};padding:4px 10px;margin:6px 0">'
                    f'<b>{i}. {STEP_ICON.get(s_["kind"], "•")} {s_["title"]}</b>'
                    f'<span style="font-size:0.78rem;color:{MUTED};margin-left:8px">{STATUS_CN[s_["status"]]}</span><br>'
                    f'<span style="font-size:0.86rem;color:{MUTED}">{demo._esc(s_["detail"])}</span></div>',
                    unsafe_allow_html=True)
        with right:
            st.markdown("**结果**")
            st.markdown(demo.verdict_badge(out["verdict"], "1.05rem"), unsafe_allow_html=True)
            st.markdown(f"**{demo.headline(out)}**")
            st.caption(f"规则层结论：{demo.VERDICT_CN[rules_mod.evaluate(text, {**rules_mod.load_rules(), 'persona': DEFAULT_P})['verdict']]}"
                       f"　·　模型调用 {out['llm_attempts']} 次")
            for q in out["hr_questions"]:
                st.markdown(f"> {q}")
            st.markdown(demo.highlight_html(text, out, LABELS), unsafe_allow_html=True)
        with st.expander("发给模型的对话"):
            for i, c in enumerate(rec.calls, 1):
                st.markdown(f"**第 {i} 次 · 发送**（{'抽取提示' if i == 1 else '纠错反馈'}）")
                st.code(c["sent"][-1600:], language=None)
                st.markdown(f"**第 {i} 次 · 模型回答**")
                st.json(c["reply"], expanded=False)
