"""界面语言：English / 中文 切换。

语言存在 session_state["lang"]，默认英文（答辩、海报用英文）。
不在 Streamlit 里运行时（测试、eval.py）一律返回英文，不读 session_state，避免告警。
用法：T("My jobs", "我的岗位")——每次渲染时调用，切换语言后下一次重跑即生效。
"""
from __future__ import annotations

import sys

LANGS = ("en", "zh")


def lang() -> str:
    if "streamlit" not in sys.modules:  # 测试 / 命令行：不为了查语言去加载 Streamlit
        return "en"
    try:
        from streamlit import runtime
        if not runtime.exists():
            return "en"
        import streamlit as st
        v = st.session_state.get("lang", "en")
        return v if v in LANGS else "en"
    except Exception:
        return "en"


def T(en: str, zh: str) -> str:
    return zh if lang() == "zh" else en
