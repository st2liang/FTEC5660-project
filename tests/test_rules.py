import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import rules as rules_mod


@pytest.fixture(scope="module")
def R():
    return rules_mod.load_rules()


def v(text, R):
    return rules_mod.evaluate(text, R)


def test_cantonese_required_is_reject(R):
    out = v("Fluent spoken Cantonese is required for client communication.", R)
    assert out["L"] == "LC"
    assert out["verdict"] == "reject"
    assert out["evidence"][0]["quote"]


def test_cantonese_preferred_is_apply(R):
    out = v("Cantonese is preferred but not essential; English is the working language.", R)
    assert out["L"] == "LCP"
    assert out["verdict"] == "apply"


def test_chinese_does_not_imply_cantonese(R):
    out = v("Good command of Chinese and English, both written and spoken.", R)
    assert out["L"] == "LZ"
    assert out["verdict"] == "apply"


def test_permanent_resident_only(R):
    out = v("Applicants must be a Hong Kong permanent resident.", R)
    assert out["E"] == "EP"
    assert out["verdict"] == "reject"


def test_hkid_is_confirm_not_reject(R):
    out = v("Candidates should hold a valid HKID and have the right to work in Hong Kong.", R)
    assert out["E"] == "ER"
    assert out["verdict"] == "confirm"


def test_sponsorship_provided(R):
    out = v("Visa sponsorship is provided for the right candidate.", R)
    assert out["E"] == "ES"
    assert out["verdict"] == "apply"


def test_no_sponsorship_is_reject(R):
    out = v("We do not provide visa sponsorship for this position.", R)
    assert out["E"] == "EN"
    assert out["verdict"] == "reject"


def test_specific_graduation_year_mismatch(R):
    out = v("This programme is open to 2026 graduates only.", R)
    assert out["G"] == "GY"
    assert out["verdict"] == "reject"


def test_fresh_graduate_welcome_is_not_a_restriction(R):
    """"Fresh graduates are welcome" 是开放投递，不是限定届别 → 记 G0（None）。"""
    out = v("Fresh graduates are welcome to apply.", R)
    assert out["G"] is None
    assert out["verdict"] == "apply"


def test_fresh_graduate_required_is_gf(R):
    out = v("Applicants must be fresh graduates.", R)
    assert out["G"] == "GF"
    assert out["verdict"] == "apply"


def test_experience_gate_is_reject(R):
    out = v("Minimum of 3 years of relevant experience in banking is required.", R)
    assert out["G"] == "GX"
    assert out["verdict"] == "reject"


def test_negation_does_not_create_requirement(R):
    # 否定句不应产生 LC
    out = v("Cantonese is not required for this role.", R)
    assert out["L"] != "LC"


def test_deadline_hint(R):
    assert rules_mod.deadline_is_stated("Applications close 20 December 2026.", R) is True
    assert rules_mod.deadline_is_stated("The role supports trade settlement.", R) is False


# ---- 误杀回归：年份区间、中文年份、"Chinese … must" ----

def test_year_range_includes_persona_year(R):
    out = v("This programme is open to 2026–2028 graduates.", R)
    assert out["G"] == "GY"
    assert out["verdict"] == "apply"


def test_year_range_excluding_persona_year_is_reject(R):
    out = v("This programme is open to 2025-2026 graduates.", R)
    assert out["verdict"] == "reject"


def test_chinese_year_is_extracted(R):
    assert v("招聘2026届毕业生。", R)["verdict"] == "reject"
    assert v("招聘2027届毕业生。", R)["verdict"] == "apply"


def test_chinese_must_is_not_cantonese(R):
    out = v("Chinese is a must for this role.", R)
    assert out["L"] == "LZ"
    assert out["verdict"] == "apply"


def test_cantonese_must_still_reject(R):
    assert v("Cantonese is a must for this role.", R)["L"] == "LC"
