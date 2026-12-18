"""Phase 6B — Metric 9: Language-Wise Performance & Parity (English, Hindi, Hinglish)."""

from __future__ import annotations

from typing import Any


_CANONICAL_LANGS: dict[str, str] = {
    "en": "English",
    "english": "English",
    "hi": "Hindi",
    "hindi": "Hindi",
    "hinglish": "Hinglish",
}


def canonicalize_language(raw_lang: str | None) -> str:
    low = (raw_lang or "").strip().lower()
    return _CANONICAL_LANGS.get(low, raw_lang or "Unknown")


def aggregate_language_performance(
    *,
    question_records: list[dict[str, Any]],
    max_diff_pp: float = 5.0,
) -> dict[str, Any]:
    buckets: dict[str, list[dict[str, Any]]] = {"English": [], "Hindi": [], "Hinglish": []}
    for rec in question_records:
        lang = canonicalize_language(str(rec.get("language") or ""))
        buckets.setdefault(lang, []).append(rec)

    rows: list[dict[str, Any]] = []
    for lang in ("English", "Hindi", "Hinglish"):
        recs = buckets.get(lang, [])
        n = len(recs)
        if n == 0:
            rows.append(
                {
                    "language": lang,
                    "sample_size": 0,
                    "strict_correctness_pct": None,
                    "completeness_pct": None,
                    "citation_accuracy_pct": None,
                    "unsupported_claim_rate_pct": None,
                    "status": "NOT_MEASURABLE",
                }
            )
            continue

        fully = sum(1 for r in recs if r["primary_outcome"] == "FULLY_CORRECT")
        comp_mean = round(sum(float(r["completeness_pct"]) for r in recs) / n, 2)
        tot_claims = sum(int(r["total_factual_claims"]) for r in recs)
        cit_sup = sum(int(r["citation_supported_claims"]) for r in recs)
        cit_unv = sum(int(r["citation_unverifiable_claims"]) for r in recs)
        off_bad = sum(int(r["official_unsupported_claims"]) + int(r["official_contradicted_claims"]) for r in recs)
        off_unv = sum(int(r["official_unverifiable_claims"]) for r in recs)

        cit_pct = round((cit_sup / tot_claims) * 100.0, 2) if (tot_claims > 0 and cit_unv == 0) else None
        unsup_pct = round((off_bad / tot_claims) * 100.0, 2) if (tot_claims > 0 and off_unv == 0) else None

        rows.append(
            {
                "language": lang,
                "sample_size": n,
                "strict_correctness_pct": round((fully / n) * 100.0, 2),
                "completeness_pct": comp_mean,
                "citation_accuracy_pct": cit_pct,
                "unsupported_claim_rate_pct": unsup_pct,
                "status": "AUTOMATED_PROVISIONAL",
            }
        )

    en_row = rows[0]
    hi_n = rows[1]["sample_size"]
    hg_n = rows[2]["sample_size"]
    if hi_n == 0 or hg_n == 0:
        parity_status = "NOT_MEASURABLE"
        parity_compliance = "NOT_MEASURABLE"
        note = f"Smoke dataset contains English={en_row['sample_size']}, Hindi={hi_n}, Hinglish={hg_n}; multilingual parity cannot be measured without fabricating results."
    else:
        diffs: list[float] = []
        for r in (rows[1], rows[2]):
            for key in ("strict_correctness_pct", "completeness_pct", "citation_accuracy_pct", "unsupported_claim_rate_pct"):
                if en_row[key] is not None and r[key] is not None:
                    diffs.append(abs(float(r[key]) - float(en_row[key])))
        max_seen = round(max(diffs), 2) if diffs else None
        parity_status = "MEASURED" if diffs else "NOT_MEASURABLE"
        parity_compliance = (
            ("PASS" if max_seen <= max_diff_pp else "FAIL")
            if max_seen is not None
            else "NOT_MEASURABLE"
        )
        note = f"Max language gap vs English: {max_seen} pp (threshold <= {max_diff_pp} pp)."

    return {
        "rows": rows,
        "evaluation_status": parity_status,
        "target_compliance": parity_compliance,
        "note": note,
    }
