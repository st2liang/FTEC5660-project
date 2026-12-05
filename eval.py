"""评测层：系统判定 vs 人工标注。

报告四个数：
1. 字段级准确率（L / E / G 三个维度，含 null）
2. 岗位级三分类一致率
3. 误杀率（label 为可投、系统判 reject 的比例）——本项目的第一指标
4. 中位判定耗时（毫秒）

用法：
    python eval.py --jobs data/jobs.csv --labels data/labels.csv
    python eval.py --jobs data/jobs.csv --labels data/labels.csv --offline
"""
from __future__ import annotations

import argparse
import re
import statistics
from typing import Any

import pandas as pd

import extract

# 标注码 → 对"非永久居民 + 粤语有限 + 需担保 + 2027 毕业"这一 persona 的影响
REJECT_CODES = {"LC", "EP", "EN", "GY", "GX"}
CONFIRM_CODES = {"ER", "EA"}

# 编码手册里的 L 类代码，用于还原 LX（多码容器）
_L_CODES = ("LC+", "LCP", "LC", "LM", "LZ", "LE")


def _label_l_set(row: Any) -> set[str] | None:
    """还原 L 标注。

    L_code 是单值字段，但编码时用 LX 表示"多码并存"，真正的代码写在 notes 里。
    返回代码集合；返回 None 表示"未提及"（L0 / 空）。
    评测用"系统代码是否落在集合内"，避免单值比较把多码标注判成错。
    """
    raw = str(row.get("L_code") or "").strip().upper()
    if not raw or raw == "L0":
        return None
    if raw != "LX":
        return {_norm_code(raw)} if _norm_code(raw) else None
    blob = f"{row.get('notes') or ''} {row.get('L_evidence') or ''}".upper()
    found = {c for c in _L_CODES if re.search(rf"(?<![A-Z]){re.escape(c)}(?![A-Z+])", blob)}
    return {("LCP" if c in {"LC+", "LCP"} else c) for c in found} or {"LX"}


def label_verdict(l_code: str | None, e_code: str | None, g_code: str | None) -> str:
    codes = {c for c in (l_code, e_code, g_code) if isinstance(c, str) and c}
    if codes & REJECT_CODES:
        return "reject"
    if codes & CONFIRM_CODES:
        return "confirm"
    return "apply"


def _norm_code(v: Any) -> str | None:
    """标注里的 L0/E0/G0 表示"未提及"，与系统输出的 None 视为同一类。"""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    s = str(v).strip().upper()
    if s == "LC+":          # 编码手册写作 LC+，代码内为 LCP
        s = "LCP"
    return None if s in {"", "NONE", "L0", "E0", "G0"} else s


def evaluate(df: pd.DataFrame, use_llm: bool = True) -> dict[str, Any]:
    """df 需含：raw_text, L_code, E_code, G_code（后三者为人工标注）。"""
    records = []
    for _, row in df.iterrows():
        out = extract.analyze(str(row["raw_text"]), use_llm=use_llm)
        label_l_set = _label_l_set(row)
        rec = {
            "id": row.get("id"),
            "label_L": _norm_code(row.get("L_code")),
            "label_E": _norm_code(row.get("E_code")),
            "label_G": _norm_code(row.get("G_code")),
            "label_L_set": "|".join(sorted(label_l_set)) if label_l_set else "",
            "sys_L": out["L"],
            "sys_E": out["E"],
            "sys_G": out["G"],
            "sys_verdict": out["verdict"],
            "latency_ms": out["latency_ms"],
            "source": out["source"],
        }
        # L 字段用集合相交判断：LX 多码标注不再被单值比较误判
        rec["L_match"] = (out["L"] is None) if label_l_set is None else (out["L"] in label_l_set)
        rec["label_verdict"] = label_verdict(rec["label_L"], rec["label_E"], rec["label_G"])
        records.append(rec)

    r = pd.DataFrame(records)
    field_acc = {}
    for f in ("E", "G"):
        field_acc[f] = float((r[f"label_{f}"].fillna("none") == r[f"sys_{f}"].fillna("none")).mean())
    field_acc["L"] = float(r["L_match"].mean())

    exact = float((r["label_verdict"] == r["sys_verdict"]).mean())
    confirm_share = float((r["sys_verdict"] == "confirm").mean())

    applicable = r[r["label_verdict"].apply(lambda v: v != "reject")]
    false_reject = float((applicable["sys_verdict"] == "reject").mean()) if len(applicable) else float("nan")

    should_reject = r[r["label_verdict"] == "reject"]
    reject_recall = float((should_reject["sys_verdict"] == "reject").mean()) if len(should_reject) else float("nan")

    return {
        "n": int(len(r)),
        "field_accuracy": {k: round(v, 4) for k, v in field_acc.items()},
        "verdict_agreement": round(exact, 4),
        "confirm_share": round(confirm_share, 4),
        "false_reject_rate": None if pd.isna(false_reject) else round(false_reject, 4),
        "reject_recall": None if pd.isna(reject_recall) else round(reject_recall, 4),
        "median_latency_ms": round(statistics.median(r["latency_ms"]), 1),
        "llm_used": bool((r["source"] == "rules+llm").any()),
        "records": records,
    }


def report(result: dict[str, Any]) -> str:
    fa = result["field_accuracy"]
    lines = [
        f"样本量: {result['n']}    LLM: {'是' if result['llm_used'] else '否（规则层）'}",
        f"字段级准确率: L={fa['L']:.1%}  E={fa['E']:.1%}  G={fa['G']:.1%}",
        f"岗位级三分类一致率: {result['verdict_agreement']:.1%}",
        f"需确认占比: {result['confirm_share']:.1%}",
        f"误杀率（第一指标，越低越好）: {result['false_reject_rate']:.1%}" if result["false_reject_rate"] is not None else "误杀率: n/a",
        f"应拒召回: {result['reject_recall']:.1%}" if result["reject_recall"] is not None else "应拒召回: n/a",
        f"中位耗时: {result['median_latency_ms']} ms/条",
    ]
    return "\n".join(lines)


def consistency(results: list[dict[str, Any]]) -> dict[str, Any]:
    """重复运行的稳定性：每条记录的字段代码与结论是否每次都一样。

    规则层是确定性的，纯规则模式下应恒为 100%；
    该指标只在接入 LLM 时有信息量（用于回答"结论可复现吗"）。
    """
    if len(results) < 2:
        return {"runs": len(results), "stable_rate": 1.0, "unstable_ids": []}
    runs = [pd.DataFrame(r["records"]).set_index("id") for r in results]
    keys = ["sys_L", "sys_E", "sys_G", "sys_verdict"]
    base = runs[0][keys].fillna("none")
    unstable = []
    for rid in base.index:
        vals = {tuple(run.loc[rid, keys].fillna("none")) for run in runs}
        if len(vals) > 1:
            unstable.append(rid)
    return {
        "runs": len(results),
        "stable_rate": round(1 - len(unstable) / len(base), 4),
        "unstable_ids": unstable,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", default="data/jobs.csv")
    ap.add_argument("--labels", default="data/labels.csv")
    ap.add_argument("--offline", action="store_true", help="只用规则层，不调用 LLM")
    ap.add_argument("--repeat", type=int, default=1, help="重复运行次数，用于检查结论稳定性")
    ap.add_argument("--dump", default="", help="把逐条结果写到这个 CSV")
    args = ap.parse_args()

    jobs = pd.read_csv(args.jobs).fillna("")
    labels = pd.read_csv(args.labels).fillna("")
    df = jobs.merge(labels, on="id", how="inner", suffixes=("", "_label"))
    if df.empty:
        raise SystemExit("jobs 与 labels 没有可匹配的 id，检查两个文件的 id 列")

    runs = [evaluate(df, use_llm=not args.offline) for _ in range(max(1, args.repeat))]
    result = runs[0]
    print(report(result))
    if len(runs) > 1:
        c = consistency(runs)
        print(f"重复 {c['runs']} 次一致性: {c['stable_rate']:.1%}"
              + (f"  不稳定 id: {', '.join(c['unstable_ids'][:8])}" if c["unstable_ids"] else ""))
    if args.dump:
        pd.DataFrame(result["records"]).to_csv(args.dump, index=False)
        print(f"逐条结果已写入 {args.dump}")


if __name__ == "__main__":
    main()
