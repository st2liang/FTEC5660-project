"""问职筛浮窗：右下角一个小机器人，点开是对话小窗口。

Streamlit 没有原生浮窗，这里用两个普通容器 + CSS 固定定位实现：
  容器里放一个看不见的标记（.js-fab-mark / .js-chat-mark），CSS 用 :has() 找到
  “直接包含这个标记的那一层容器”，把它钉在右下角。兼容 1.3x 与 1.4x+ 两种 DOM。
对话逻辑全部复用 assistant.run（工具调用循环），这里只负责界面。
"""
from __future__ import annotations

import base64
import html

import streamlit as st

import assistant
import extract
import store
import ui
from i18n import T

MASCOT = base64.b64encode((ui.ASSETS / "mascot.svg").read_bytes()).decode()
MASCOT_URI = f"data:image/svg+xml;base64,{MASCOT}"

SUGGEST = [("Which jobs should I apply to first this week?", "这周我该先投哪几个？"),
           ("Why am I not eligible for some jobs?", "为什么有的岗位判我不符合？"),
           ("Pick a job to check and draft an email to HR", "挑一个需确认的岗位，帮我写封问 HR 的邮件")]

# 只命中“直接子元素里带标记”的那一层容器，避免把外层整页也固定住
_EL = ':is(.element-container, [data-testid="stElementContainer"], [data-testid="element-container"])'
FAB = f'div[data-testid="stVerticalBlock"]:has(> {_EL} .js-fab-mark)'
PANEL = f'div[data-testid="stVerticalBlock"]:has(> {_EL} .js-chat-mark)'
MSGS = f'div[data-testid="stVerticalBlock"]:has(> {_EL} .js-msgs-mark)'

CSS = f"""
<style>
/* 固定定位的容器在页面流里只剩空壳，新版用 key 找到外层壳子，去掉它占的间距 */
div:not([data-testid="stVerticalBlock"]):has(> .st-key-js_fab),
div:not([data-testid="stVerticalBlock"]):has(> .st-key-js_panel) {{ display: contents; }}
{FAB} {{ position: fixed; right: 26px; bottom: 24px; z-index: 999990; width: auto !important;
  flex-direction: row !important; align-items: center; gap: 10px !important; }}
/* 1.3x 会给每个元素写死宽度（按主栏宽度算），浮窗里要改成按内容 / 按窗口宽度 */
{FAB} *:not(button) {{ width: auto !important; }}
{FAB} > {_EL} {{ flex: 0 0 auto !important; }}
{FAB} button {{ width: 66px !important; height: 66px !important; min-height: 0 !important; padding: 0 !important;
  border-radius: 50% !important; border: none !important; color: transparent !important;
  background: #fff url("{MASCOT_URI}") center / 58px no-repeat !important;
  box-shadow: 0 6px 20px rgba(31,111,209,.32), 0 1px 3px rgba(15,23,42,.12) !important;
  transition: transform .18s ease, box-shadow .18s ease; }}
{FAB} button:hover {{ transform: translateY(-2px) scale(1.05); box-shadow: 0 10px 26px rgba(31,111,209,.38) !important; }}
{FAB} button p {{ font-size: 0 !important; }}
.js-fab-mark {{ background: #eaf2fd; border: 1px solid #9cc3f0; border-radius: 14px 14px 4px 14px;
  padding: 7px 12px; font-size: .85rem; font-weight: 600; color: #1757ac; box-shadow: 0 4px 14px rgba(31,111,209,.18);
  white-space: nowrap; animation: js-pop .35s ease-out; }}
.js-fab-mark.hide {{ display: none; }}
@keyframes js-pop {{ from {{ opacity: 0; transform: translateY(6px); }} to {{ opacity: 1; transform: none; }} }}

{PANEL} {{ position: fixed; right: 26px; bottom: 102px; z-index: 999991; width: 384px !important;
  max-width: calc(100vw - 40px); max-height: calc(100vh - 140px); overflow: hidden;
  background: #fff; border: 1px solid rgba(15,23,42,.10); border-radius: 18px; padding: 14px 14px 10px;
  box-shadow: 0 18px 50px rgba(15,23,42,.20); gap: 8px !important; animation: js-pop .22s ease-out; }}
{PANEL} > {_EL}:has(.js-chat-mark), {MSGS} > {_EL}:has(.js-msgs-mark) {{ display: none; }}
{PANEL} :is(.element-container, [data-testid="stElementContainer"], .stMarkdown, [data-testid="stMarkdown"],
  [data-testid="stVerticalBlock"], [data-testid="stVerticalBlockBorderWrapper"], [data-testid="stForm"],
  [data-testid="stHorizontalBlock"], .stButton, .stTextInput) {{ width: 100% !important; max-width: 100% !important; }}
{PANEL} [data-testid="column"], {PANEL} [data-testid="stColumn"] {{ min-width: 0 !important; }}
.js-chat-head {{ display: flex; align-items: center; gap: 10px; }}
.js-chat-head img {{ width: 36px; height: 36px; }}
.js-chat-head .t {{ font-weight: 700; color: #191919; font-size: 1rem; line-height: 1.2; }}
.js-chat-head .s {{ font-size: .76rem; color: #6b7280; }}
{PANEL} button[kind="secondary"] {{ border-radius: 999px; }}

/* column-reverse 让新消息贴底、默认停在最新一条。新版 Streamlit 给容器写了 justify-content: start，
   在 reverse 方向上会把内容往“不可滚动”的一侧溢出，必须改回 flex-start（= 底部），溢出才朝上、能滚动 */
{MSGS} {{ flex-direction: column-reverse !important; justify-content: flex-start !important;
  overflow-y: auto; max-height: calc(100vh - 330px);
  min-height: 120px; padding: 2px 4px 2px 0; gap: 10px !important; }}
{MSGS} > * {{ flex-shrink: 0 !important; }}
.js-bub-u {{ margin-left: auto; max-width: 82%; width: fit-content; background: #257de0; color: #fff;
  border-radius: 14px 14px 4px 14px; padding: 7px 11px; font-size: .88rem; line-height: 1.5; }}
.js-bub-a {{ font-size: .88rem; }}
.js-tools {{ font-size: .74rem; color: #6b7280; margin-bottom: 2px; }}
.js-hello {{ background: #f4f8fe; border-radius: 12px; padding: 10px 12px; font-size: .86rem; color: #1f2937; line-height: 1.6; }}
{PANEL} [data-testid="stForm"] {{ border: 1px solid rgba(15,23,42,.12); border-radius: 12px; padding: 6px 8px; }}
{PANEL} [data-testid="stMarkdownContainer"] p {{ margin-bottom: .35rem; }}
{PANEL} [data-testid="InputInstructions"] {{ display: none; }}
{PANEL} [data-testid="stMarkdownContainer"] li {{ font-size: .86rem; }}
</style>
"""


def _box(key: str):
    """带 key 的容器（1.42+ 会加 class st-key-<key>，用来去掉占位间距）；旧版退回普通容器。"""
    try:
        return st.container(key=key)
    except TypeError:
        return st.container()


def _toggle() -> None:
    st.session_state["fab_open"] = not st.session_state.get("fab_open", False)


def _launcher(is_open: bool) -> None:
    with _box("js_fab"):
        tip = T("Questions? Ask me", "有问题？问我") if not is_open else ""
        st.markdown(f'<div class="js-fab-mark{"" if tip else " hide"}">{tip}</div>', unsafe_allow_html=True)
        st.button(T("Ask JobSieve", "问职筛"), key="fab_toggle", on_click=_toggle, help=T("Ask JobSieve", "问职筛") if not is_open else T("Close", "收起"))


def _message(m: dict) -> None:
    with st.container():
        if m["role"] == "user":
            st.markdown(f'<div class="js-bub-u">{html.escape(m["content"])}</div>', unsafe_allow_html=True)
            return
        if m.get("steps"):
            names = T(", ", "、").join(dict.fromkeys(T(*assistant.TOOL_NAME[s["tool"]]) if s["tool"] in assistant.TOOL_NAME
                                                  else s["tool"] for s in m["steps"]))
            st.markdown(f'<div class="js-tools">🔧 {html.escape(names)}</div>', unsafe_allow_html=True)
        st.markdown(m["content"])


def _ask(profile: dict, question: str) -> None:
    chat = st.session_state.setdefault("chat", [])
    chat.append({"role": "user", "content": question})
    tb = assistant.Toolbox(ui.my_jobs(profile), profile, store.mark_applied)
    history = [{"role": m["role"], "content": m["content"]} for m in chat]
    try:
        res = assistant.run(history, tb)
    except Exception as exc:  # 网络 / 额度问题不让页面崩
        res = {"reply": T("The model call failed: ", "调用模型失败：") + str(exc), "steps": []}
    chat.append({"role": "assistant", "content": res["reply"], "steps": res["steps"]})
    if tb.changed:
        st.session_state["fab_toast"] = T("Job status updated", "已更新岗位状态")


def _panel(profile: dict) -> None:
    with _box("js_panel"):
        st.markdown('<div class="js-chat-mark"></div>', unsafe_allow_html=True)
        h1, h2 = st.columns([5, 1], vertical_alignment="center")
        h1.markdown(f'<div class="js-chat-head"><img src="{MASCOT_URI}"><div><div class="t">{T("Ask JobSieve", "问职筛")}</div>'
                    f'<div class="s">{T("Jobs · schedule · HR emails · mark applied", "查岗位 · 排日程 · 写 HR 邮件 · 标记已投递")}</div></div></div>',
                    unsafe_allow_html=True)
        h2.button("✕", key="fab_close", on_click=_toggle, help=T("Close", "收起"))

        if not extract.llm_available():
            st.markdown('<div class="js-hello">' + T(
                'The assistant needs an LLM. Add <code>DEEPSEEK_API_KEY</code> to <code>.env</code> in the repository '
                'root and restart. Everything else works without it.',
                '问职筛需要大模型。在仓库根目录的 <code>.env</code> 里写入 <code>DEEPSEEK_API_KEY</code> '
                '后重启即可使用；其他功能不受影响。') + '</div>',
                        unsafe_allow_html=True)
            return

        chat = st.session_state.setdefault("chat", [])
        pending = None
        with st.container():
            st.markdown('<div class="js-msgs-mark"></div>', unsafe_allow_html=True)
            # 容器是 column-reverse（新消息贴底），所以倒序渲染
            for m in reversed(chat):
                _message(m)
            if not chat:
                with st.container():
                    st.markdown('<div class="js-hello">' + T(
                        'Hi! I can go through your saved jobs, plan your applications and draft emails to HR. '
                        'The rules decide each result; I explain and help.',
                        '你好！我能帮你看保存的岗位、排投递日程、给 HR 起草确认邮件。结论由系统规则决定，我只负责解释和跑腿。')
                        + '</div>',
                                unsafe_allow_html=True)
                    for i, pair in enumerate(SUGGEST):
                        q = T(*pair)
                        if st.button(q, key=f"fab_sg_{i}", **ui.FULL):
                            pending = q

        with st.form("fab_form", clear_on_submit=True, border=False):
            c1, c2 = st.columns([5, 1.3], vertical_alignment="bottom")
            typed = c1.text_input(T("Question", "问题"), placeholder=T("Ask about your jobs…", "问问你的岗位…"),
                                  label_visibility="collapsed", key="fab_q")
            sent = c2.form_submit_button(T("Send", "发送"), type="primary", **ui.FULL)
        if sent and typed.strip():
            pending = typed.strip()

        if chat and st.button(T("Clear chat", "清空对话"), key="fab_clear"):
            st.session_state["chat"] = []
            st.rerun()

        if pending:
            with st.spinner(T("Thinking…", "思考中…")):
                _ask(profile, pending)
            st.rerun()


def render(profile: dict) -> None:
    """在每个产品页面调用一次。浮窗位置固定，不影响页面布局。"""
    st.markdown(CSS, unsafe_allow_html=True)
    if "fab_toast" in st.session_state:
        st.toast(st.session_state.pop("fab_toast"), icon="✅")
    is_open = st.session_state.get("fab_open", False)
    if is_open:
        _panel(profile)
    _launcher(is_open)
