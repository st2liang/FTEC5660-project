"""产品页面共用的组件：判定缓存、岗位卡片、岗位详情。"""
from __future__ import annotations

import html
import inspect
from pathlib import Path

import pandas as pd
import streamlit as st

import demo
import extract
import plan as plan_mod
import store
from i18n import T, lang

MUTED = "#6b7280"


def legend() -> str:
    return T("Red = does not fit you　Yellow = unclear, check first　Blue = noted, does not affect the result",
             "红色 = 不符合你的条件　黄色 = 写得不清楚，需要确认　蓝色 = 记录一下，不影响结论")


def fmt_date(d) -> str:
    return T(f"{d.day} {d:%b}", f"{d.month}月{d.day}日")
ASSETS = Path(__file__).with_name("assets")

# 撑满容器宽度：新版 Streamlit 用 width="stretch"，旧版（<1.46 左右）只有 use_container_width。
# use_container_width 已弃用、计划移除，所以按 st.button 是否有 width 参数来选。
FULL = ({"width": "stretch"} if "width" in inspect.signature(st.button).parameters
        else {"use_container_width": True})

CSS = """
<style>
:root { --js-blue:#257de0; --js-ink:#191919; --js-muted:#6b7280; --js-line:rgba(15,23,42,.09); }
.block-container { padding-top: 4rem; padding-bottom: 3rem; max-width: 1200px; }
footer, [data-testid="stDecoration"] { display: none !important; }
/* 只装 <style> 的元素不占位置（样式照样生效） */
:is(.element-container, [data-testid="stElementContainer"]):has(style) { display: none !important; }

.js-head { margin: 0 0 1.2rem; }
.js-h1 { font-size: 1.65rem; font-weight: 700; letter-spacing: -.01em; color: var(--js-ink); line-height: 1.3; }
.js-sub { color: var(--js-muted); font-size: .92rem; margin-top: .3rem; max-width: 760px; }

.js-stats { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin: .2rem 0 1.1rem; }
.js-stat { background: #fff; border: 1px solid var(--js-line); border-radius: 12px; padding: 12px 16px;
  box-shadow: 0 1px 2px rgba(15,23,42,.04); }
.js-stat .k { font-size: .82rem; color: var(--js-muted); display: flex; align-items: center; gap: 7px; }
.js-stat .dot { width: 9px; height: 9px; border-radius: 50%; display: inline-block; }
.js-stat .v { font-size: 1.75rem; font-weight: 700; color: var(--js-ink); line-height: 1.25; margin-top: 2px; }
.js-stat .h { font-size: .76rem; color: var(--js-muted); }

/* 单选做成胶囊：兼容 1.3x（label 直接子元素）与 1.4x+（多一层 div）两种 DOM */
div[role="radiogroup"] { gap: 8px !important; flex-wrap: wrap; }
div[role="radiogroup"] label { border: 1px solid var(--js-line); border-radius: 999px; padding: 5px 14px !important;
  background: #fff; margin: 0 !important; transition: background .15s, border-color .15s; cursor: pointer; }
div[role="radiogroup"] label div:not([data-testid="stMarkdownContainer"]):not(:has([data-testid="stMarkdownContainer"])):not([data-testid="stMarkdownContainer"] *) { display: none !important; }
div[role="radiogroup"] label:hover { border-color: #9cc3f0; }
div[role="radiogroup"] label:has(input:checked) { background: #eaf2fd; border-color: var(--js-blue); }
div[role="radiogroup"] label:has(input:checked) p { color: #1757ac; font-weight: 600; }

.js-card { border-left: 3px solid var(--c); padding: 1px 0 1px 14px; }
.js-title { font-weight: 650; font-size: 1.02rem; color: var(--js-ink); margin-left: 8px; }
.js-meta { font-size: .84rem; color: var(--js-muted); margin-top: 6px; display: flex; flex-wrap: wrap; gap: 6px 10px; align-items: center; }
.js-tag { display: inline-block; padding: 1px 8px; border-radius: 6px; background: #f1f5f9; color: #475569; font-size: .78rem; }
.js-tag.due { background: #fff4d6; color: #7a5300; }
.js-tag.done { background: #e7f6ea; color: #17642a; }
.js-why { font-size: .88rem; color: #374151; margin-top: 6px; }

.js-panel { background: #f8fafc; border: 1px solid var(--js-line); border-radius: 12px; padding: 14px 16px; }
.js-label { font-size: .78rem; font-weight: 650; color: var(--js-muted); letter-spacing: .02em; margin: 14px 0 6px; }
.js-quote { border-left: 3px solid var(--c); background: #fff; border-radius: 0 8px 8px 0; padding: 6px 10px; margin: 6px 0; font-size: .86rem; }
.js-quote b { font-size: .78rem; color: var(--js-muted); font-weight: 650; }
.js-ask { background: #fff; border: 1px dashed #c7d2e0; border-radius: 8px; padding: 8px 10px; margin: 6px 0; font-size: .86rem; color: #1f2937; }

.js-day { display: flex; gap: 14px; align-items: baseline; margin: 1.1rem 0 .4rem; }
.js-day .n { font-size: 1.15rem; font-weight: 700; color: var(--js-ink); }
.js-day .w { font-size: .86rem; color: var(--js-muted); }
.js-day .today { background: var(--js-blue); color: #fff; border-radius: 999px; padding: 1px 10px; font-size: .78rem; font-weight: 600; }

.js-steps { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; margin: 0 0 1.3rem; }
.js-step { background: #fff; border: 1px solid var(--js-line); border-radius: 12px; padding: 12px 16px; }
.js-step .no { display: inline-flex; width: 22px; height: 22px; border-radius: 50%; background: #eaf2fd; color: #1757ac;
  font-weight: 700; font-size: .8rem; align-items: center; justify-content: center; margin-right: 8px; }
.js-step .t { font-weight: 650; color: var(--js-ink); }
.js-step .d { font-size: .82rem; color: var(--js-muted); margin-top: 4px; }

[data-testid="stSidebar"] .js-prof { background: #fff; border: 1px solid var(--js-line); border-radius: 10px;
  padding: 10px 12px; font-size: .83rem; line-height: 1.7; color: #374151; }
[data-testid="stSidebar"] .js-side-k { font-size: .74rem; font-weight: 650; color: var(--js-muted); letter-spacing: .04em; margin: 4px 0 6px; }
.stButton button, .stDownloadButton button { border-radius: 8px; }
[data-testid="stExpander"] details { border-radius: 10px; }
</style>
"""


# 语言切换按钮：右上角固定位置（与浮窗同样的做法：容器里放标记，CSS 用 :has() 找到那一层容器钉住）
_EL = ':is(.element-container, [data-testid="stElementContainer"], [data-testid="element-container"])'
_LANG = f'div[data-testid="stVerticalBlock"]:has(> {_EL} .js-lang-mark)'
LANG_CSS = f"""
<style>
div:not([data-testid="stVerticalBlock"]):has(> .st-key-js_lang) {{ display: contents; }}
{_LANG} {{ position: fixed; top: 12px; right: 64px; z-index: 999995; width: auto !important; gap: 0 !important; }}
{_LANG} *:not(button) {{ width: auto !important; }}
{_LANG} > {_EL}:has(.js-lang-mark) {{ display: none; }}
{_LANG} button {{ min-height: 0 !important; padding: 3px 14px !important; border-radius: 999px !important;
  background: #fff !important; border: 1px solid rgba(15,23,42,.16) !important; }}
{_LANG} button p {{ font-size: .82rem !important; font-weight: 600; }}
</style>
"""


def _flip_lang() -> None:
    st.session_state["lang"] = "en" if lang() == "zh" else "zh"


def lang_switch() -> None:
    """右上角的 English / 中文 切换。每次运行在 app.py 里调用一次。"""
    st.markdown(LANG_CSS, unsafe_allow_html=True)
    try:
        box = st.container(key="js_lang")
    except TypeError:  # 1.3x 没有 key 参数
        box = st.container()
    with box:
        st.markdown('<div class="js-lang-mark"></div>', unsafe_allow_html=True)
        st.button("中文" if lang() == "en" else "English", key="lang_btn", on_click=_flip_lang,
                  help=T("Switch the interface to Chinese", "切换为英文界面"))


def apply_style() -> None:
    """全局样式与品牌标识；在 app.py 里每次运行时调用。"""
    st.markdown(CSS, unsafe_allow_html=True)
    try:  # size 参数 1.39 起才有
        st.logo(str(ASSETS / "logo.svg"), icon_image=str(ASSETS / "icon.svg"), size="large")
    except TypeError:
        st.logo(str(ASSETS / "logo.svg"), icon_image=str(ASSETS / "icon.svg"))


def page_header(title: str, sub: str = "") -> None:
    st.markdown(f'<div class="js-head"><div class="js-h1">{html.escape(title)}</div>'
                + (f'<div class="js-sub">{sub}</div>' if sub else "") + "</div>", unsafe_allow_html=True)


def stat_cards(items: list[tuple]) -> None:
    """items: [(标题, 数值, 圆点颜色或 None, 说明)]"""
    cells = []
    for k, v, color, hint in items:
        dot = f'<span class="dot" style="background:{color}"></span>' if color else ""
        cells.append(f'<div class="js-stat"><div class="k">{dot}{html.escape(k)}</div>'
                     f'<div class="v">{v}</div><div class="h">{html.escape(hint)}</div></div>')
    st.markdown(f'<div class="js-stats">{"".join(cells)}</div>', unsafe_allow_html=True)


def job_card_html(r) -> str:
    v = r["verdict"]
    d = plan_mod.parse_deadline(r["deadline"])
    tags = [f'<span class="js-tag due">{deadline_text(r)}</span>' if d else f'<span class="js-tag">{deadline_text(r)}</span>']
    if r["status"] == store.STATUS_APPLIED:
        tags.append(f'<span class="js-tag done">{T("Applied", "已投递")} {html.escape(str(r["applied_at"]))}</span>')
    if r["override"]:
        tags.append(f'<span class="js-tag">{T("Overridden by you", "已手动改判")}</span>')
    return (
        f'<div class="js-card" style="--c:{demo.VERDICT_COLOR[v]}">'
        f'<div>{demo.verdict_badge(v, "0.8rem")}<span class="js-title">{html.escape(demo.short(r["title"], 80))}</span></div>'
        f'<div class="js-meta"><span>{html.escape(demo.short(r["company"], 48))}</span>{"".join(tags)}</div>'
        f'<div class="js-why">{html.escape(headline({**r["out"], "verdict": v}))}</div></div>'
    )


def use_llm() -> bool:
    return bool(st.session_state.get("use_llm")) and extract.llm_available()


@st.cache_data(show_spinner=False, max_entries=2000)
def _analyze(text: str, persona_items: tuple, llm: bool) -> dict:
    return extract.analyze(text, persona=dict(persona_items), use_llm=llm)


def analyze(text: str, persona: dict) -> dict:
    return _analyze(text, tuple(sorted(persona.items())), use_llm())


def my_jobs(profile: dict) -> pd.DataFrame:
    """我的岗位 + 当前画像下的判定。用户改判优先于系统结论。"""
    df = store.load_jobs()
    if df.empty:
        return df.assign(sys_verdict=[], verdict=[], out=[])
    persona = store.persona_of(profile)
    outs = [analyze(t, persona) for t in df["raw_text"]]
    df = df.assign(out=outs, sys_verdict=[o["verdict"] for o in outs])
    df["verdict"] = df.apply(lambda r: r["override"] or r["sys_verdict"], axis=1)
    df["company"] = df["company"].replace("", demo.no_company())
    df["title"] = df.apply(lambda r: r["title"] or store.guess_title(r["raw_text"]), axis=1)
    return df


def deadline_text(r) -> str:
    d = plan_mod.parse_deadline(r["deadline"])
    if not d:
        return T("Rolling", "滚动招聘")
    return T(f"Due {fmt_date(d)}", f"{fmt_date(d)}截止")


headline = demo.headline


def evidence_html(out: dict) -> str:
    """原文依据 + HR 问题，右侧面板用。"""
    parts = []
    quotes = []
    labels = demo.code_labels()
    for ev in out["evidence"]:
        kind = demo.evidence_kind(ev, out["field_severity"])
        color = demo.NOTE_COLOR if kind == "note" else demo.VERDICT_COLOR[kind]
        quotes.append(f'<div class="js-quote" style="--c:{color}"><b>{html.escape(labels.get(ev["code"], ev["code"]))}</b><br>'
                      f'“{html.escape(demo.short(ev["quote"], 220))}”</div>')
    if quotes:
        parts.append(f'<div class="js-label">{T("EVIDENCE FROM THE POSTING", "原文依据")}</div>' + "".join(quotes))
    if out["hr_questions"]:
        parts.append(f'<div class="js-label">{T("QUESTIONS TO ASK HR", "可以这样问 HR")}</div>'
                     + "".join(f'<div class="js-ask">{html.escape(q)}</div>' for q in out["hr_questions"]))
    if out.get("injection"):
        parts.append(f'<div class="js-label">{T("NOTE", "注意")}</div><div class="js-ask">'
                     + T("This posting contains lines that look like instructions to AI tools. "
                         "They were ignored and do not affect the result.",
                         "这条岗位里有疑似写给 AI 的指令，已忽略，不影响结论。") + '</div>')
    return "".join(parts)


def detail(r, profile: dict, key: str) -> None:
    """岗位详情：左边原文高亮，右边结论面板 + 操作。"""
    out = r["out"]
    left, right = st.columns([1.45, 1], gap="large")
    with left:
        st.markdown(demo.highlight_html(r["raw_text"], out, demo.code_labels()), unsafe_allow_html=True)
        st.caption(legend())
    with right:
        info = (f'<div class="js-panel">{demo.verdict_badge(r["verdict"], "0.95rem")}'
                f'<div style="font-weight:650;margin-top:10px;color:#191919">{html.escape(headline({**out, "verdict": r["verdict"]}))}</div>')
        if r["override"]:
            sysv, why = demo.vname(r["sys_verdict"]), html.escape(r["override_reason"] or "—")
            info += ('<div class="js-meta">' + T(f'You overrode this. The system said "{sysv}". Reason: {why}',
                                                 f'你已手动改判，系统原结论是“{sysv}”。理由：{why}') + '</div>')
        info += evidence_html(out)
        link = f'　·　<a href="{html.escape(r["url"])}" target="_blank">{T("Original post", "原帖")}</a>' if r["url"] else ""
        info += (f'<div class="js-meta" style="margin-top:12px">{deadline_text(r)}　·　'
                 f'{T("Added", "加入于")} {r["crawled_at"]}{link}</div></div>')
        st.markdown(info, unsafe_allow_html=True)

        jid = r["id"]
        b1, b2, b3 = st.columns(3)
        if r["status"] == store.STATUS_APPLIED:
            b1.button(T("✓ Applied", "✓ 已投递"), key=f"ap_{key}", disabled=True, **FULL)
        elif b1.button(T("Mark applied", "标记已投递"), key=f"ap_{key}", type="primary", **FULL):
            store.mark_applied(jid)
            st.rerun()
        with b2.popover(T("Override", "改判"), **FULL):
            st.caption(T("The system only does a first screen. After checking with HR, you can change the result and record why.",
                         "系统只做初筛。问过 HR 或自己核实后，可以改判并写下理由。"))
            new = st.radio(T("Change to", "改为"), demo.VERDICTS, format_func=lambda v: f"{demo.VERDICT_ICON[v]} {demo.vname(v)}",
                           horizontal=True, key=f"ov_{key}",
                           index=demo.VERDICTS.index(r["verdict"]))
            why = st.text_input(T("Reason (required)", "理由（必填）"), key=f"why_{key}",
                                placeholder=T("e.g. HR confirmed Mandarin is fine", "例：HR 回复普通话可以"))
            if st.button(T("Save", "保存"), key=f"ovs_{key}", disabled=not why.strip()):
                store.update_job(jid, override="" if new == r["sys_verdict"] else new, override_reason=why.strip())
                st.rerun()
        if b3.button(T("Remove", "移除"), key=f"rm_{key}", **FULL):
            store.update_job(jid, status=store.STATUS_REMOVED)
            st.rerun()


def card_label(r) -> str:
    icon = demo.VERDICT_ICON[r["verdict"]]
    status = T("　· Applied", "　· 已投递") if r["status"] == store.STATUS_APPLIED else ""
    return f"{icon} {demo.vname(r['verdict'])}　{demo.short(r['title'], 48)}　—　{demo.short(r['company'], 28)}　· {deadline_text(r)}{status}"


def sidebar_footer(profile: dict) -> None:
    with st.sidebar:
        st.markdown(f'<div class="js-side-k">{T("MY PROFILE", "我的画像")}</div>', unsafe_allow_html=True)
        st.markdown('<div class="js-prof">' + store.describe(profile).replace("　·　", "<br>") + "</div>",
                    unsafe_allow_html=True)
        st.page_link("views/profile.py", label=T("Edit profile", "修改画像"), icon=":material/edit:")
        if extract.llm_available():
            st.toggle(T("Use the LLM for ambiguous wording", "用 LLM 复核模糊表述"), key="use_llm",
                      help=T("Wording the rules cannot settle is reviewed by the model. The model can only move a job "
                             "to “Check first”; it can never mark a job “Not eligible” on its own.",
                             "规则判不了的模糊写法交给模型复核；模型只能把结论推向“需确认”，不能单独判“不符合”"))
        st.caption(T("Your profile and jobs stay on this machine.", "画像和岗位只保存在本机。")
                   + ("" if use_llm() else T(" Rules-only mode: works offline.", "当前为纯规则模式，可离线使用。")))
