"""界面语言切换：同一份判定结果，换语言只换显示文字，不换结论。"""
import demo
import extract
import i18n


def _zh(monkeypatch):
    monkeypatch.setattr(i18n, "lang", lambda: "zh")
    monkeypatch.setattr(demo, "lang", lambda: "zh")


TEXT = "Requirements: Hong Kong permanent residents only."


def test_default_is_english_outside_streamlit():
    assert i18n.lang() == "en"
    out = extract.analyze(TEXT, persona=demo.PERSONAS[demo.DEFAULT_PERSONA], use_llm=False)
    assert demo.headline(out) == "Does not fit your profile: Permanent residents only"


def test_chinese_labels(monkeypatch):
    out = extract.analyze(TEXT, persona=demo.PERSONAS[demo.DEFAULT_PERSONA], use_llm=False)
    _zh(monkeypatch)
    assert out["verdict"] == "reject"
    assert demo.vname("reject") == "不符合"
    assert demo.headline(out) == "不符合你的条件：仅限永久居民"
    assert demo.persona_name(demo.DEFAULT_PERSONA) == "内地硕士（默认）"


def test_every_rule_label_has_chinese():
    en, zh = demo._code_labels("en"), demo._code_labels("zh")
    assert en.keys() == zh.keys()
    assert all(zh[c] != en[c] for c in en)
