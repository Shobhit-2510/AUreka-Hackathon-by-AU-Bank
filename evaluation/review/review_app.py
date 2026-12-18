"""Phase 4B - Standalone Local Streamlit Ground-Truth Review & Progress Dashboard."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

# Ensure evaluation/ root is importable when launched via `streamlit run review/review_app.py`
EVAL_ROOT = Path(__file__).resolve().parents[1]
if str(EVAL_ROOT) not in sys.path:
    sys.path.insert(0, str(EVAL_ROOT))

import pandas as pd
import pymupdf
import streamlit as st
from bs4 import BeautifulSoup, Comment

from review.finalize_ground_truth import finalize_verified_ground_truth
from review.review_store import apply_review_action, sync_review_store
from verification.verify_benchmark import load_jsonl


@st.cache_data(show_spinner=False)
def _load_approved_sources_map(eval_root_str: str) -> dict[str, dict[str, Any]]:
    path = Path(eval_root_str) / "data/benchmark/approved_sources.jsonl"
    return {str(s["url_id"]): s for s in load_jsonl(path)}


@st.cache_data(show_spinner=False)
def _read_raw_source_preview(eval_root_str: str, raw_rel_path: str, page_number: int | None = None) -> str:
    if not raw_rel_path:
        return "(No raw file path recorded.)"
    abs_path = Path(eval_root_str) / raw_rel_path
    if not abs_path.exists():
        return f"(Raw file missing at {abs_path})"
    if raw_rel_path.lower().endswith(".pdf"):
        try:
            doc = pymupdf.open(str(abs_path))
            total_pages = len(doc)
            if page_number and 1 <= int(page_number) <= total_pages:
                p_idx = int(page_number) - 1
                header = f"[Raw PDF: {raw_rel_path} | Showing Page {page_number} of {total_pages}]\n\n"
                txt = header + (doc[p_idx].get_text("text") or "")
            else:
                snippets = [f"--- Page {i + 1} ---\n{doc[i].get_text('text') or ''}" for i in range(min(total_pages, 3))]
                txt = f"[Raw PDF: {raw_rel_path} | {total_pages} pages]\n\n" + "\n".join(snippets)
            doc.close()
            return txt[:6500]
        except Exception as exc:  # noqa: BLE001
            return f"(Failed reading PDF {raw_rel_path}: {exc})"
    try:
        raw_html = abs_path.read_bytes().decode("utf-8", errors="replace")
        soup = BeautifulSoup(raw_html, "lxml")
        for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
            c.extract()
        for t in soup(["script", "style", "noscript", "svg"]):
            t.decompose()
        return soup.get_text("\n", strip=True)[:6500]
    except Exception as exc:  # noqa: BLE001
        return f"(Failed reading HTML {raw_rel_path}: {exc})"


def _filter_dataframe(
    dec_df: pd.DataFrame,
    records_by_qid: dict[str, dict[str, Any]],
    priority_filter: str,
    status_filter: str,
    category_filter: str,
    qtype_filter: str,
    lang_filter: str,
    financial_only: bool,
    pending_only: bool,
    search_query: str,
) -> pd.DataFrame:
    df = dec_df.copy()
    if df.empty:
        return df

    if priority_filter != "All":
        df = df[df["review_priority_tier"] == priority_filter]
    if status_filter != "All":
        mask = (df["automated_verification_status"] == status_filter) | (df["human_verification_status"] == status_filter)
        df = df[mask]
    if category_filter != "All":
        df = df[df["primary_category"] == category_filter]
    if qtype_filter != "All":
        df = df[df["question_type"] == qtype_filter]
    if lang_filter != "All":
        df = df[df["language"] == lang_filter]
    if financial_only:
        df = df[df["has_financial_inconsistency"].astype(str).str.lower().isin({"true", "1", "yes"})]
    if pending_only:
        df = df[~df["human_verification_status"].isin({"HUMAN_VERIFIED", "REJECTED"})]
    if search_query.strip():
        q_low = search_query.strip().lower()
        keep_ids = {
            qid
            for qid, rec in records_by_qid.items()
            if q_low in qid.lower()
            or q_low in str(rec.get("question") or "").lower()
            or q_low in str(rec.get("expected_answer") or "").lower()
        }
        df = df[df["question_id"].isin(keep_ids)]
    return df.reset_index(drop=True)


def _render_progress_tab(summary: dict[str, Any], allow_partial: bool) -> None:
    st.subheader("Ground-Truth Review Progress Dashboard")
    src_cov = summary["source_coverage"]
    gate = summary["split_gate_readiness"]

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Total Cases", summary["total_cases"])
    c2.metric("Auto-Validated (AUTO_PASS)", summary["automatically_validated_cases"])
    c3.metric("Phase 4B Corrected / Replaced", summary["corrected_cases"])
    c4.metric("Human-Approved", summary["human_approved_cases"])
    c5.metric("Rejected", summary["rejected_cases"])

    c6, c7, c8, c9 = st.columns(4)
    c6.metric("Pending Review", summary["pending_cases"])
    c7.metric("Completion %", f"{summary['completion_percentage']:.1f}%")
    c8.metric(
        "Source URL Coverage",
        f"{src_cov['unique_sources_in_review_pool']}/{src_cov['total_approved_sources']} ({src_cov['pool_source_coverage_pct']}%)",
    )
    c9.metric("500-Case Approval Shortfall", gate["human_approved_shortfall"])

    st.progress(min(1.0, float(summary["completion_percentage"]) / 100.0))

    col_left, col_mid, col_right = st.columns(3)
    with col_left:
        st.markdown("#### Priority Tiers")
        tier_rows = [
            {"Priority Tier": k, "Total": v["total"], "Human Approved": v["human_approved"]}
            for k, v in summary["priority_tier_coverage"].items()
        ]
        st.dataframe(pd.DataFrame(tier_rows), width="stretch", hide_index=True)

    with col_mid:
        st.markdown("#### Language Coverage")
        lang_rows = [
            {"Language": k, "Total": v["total"], "Human Approved": v["human_approved"]}
            for k, v in summary["language_coverage"].items()
        ]
        st.dataframe(pd.DataFrame(lang_rows), width="stretch", hide_index=True)

    with col_right:
        st.markdown("#### Banking Category Coverage")
        cat_rows = [
            {"Category": k, "Total": v["total"], "Human Approved": v["human_approved"]}
            for k, v in summary["category_coverage"].items()
        ]
        st.dataframe(pd.DataFrame(cat_rows), width="stretch", hide_index=True)

    st.divider()
    st.markdown("#### Final Ground-Truth & Stratified Split Release Gate (`50 / 150 / 300`)")
    if gate["ready_for_full_finalization"]:
        st.success("All 500 cases have independent human approval. Ready to emit finalized splits.")
    else:
        st.warning(
            f"Finalization blocked for full 500 release: {summary['human_approved_cases']}/500 human-approved "
            f"(shortfall={gate['human_approved_shortfall']}, correction_requested={summary['correction_requested_cases']}, "
            f"invalidated={summary['invalidated_cases']})."
        )

    if st.button("Run Finalization Gate Check"):
        res = finalize_verified_ground_truth(EVAL_ROOT, allow_partial_release=allow_partial)
        if res["finalized"]:
            st.success(res["message"])
            st.json(res)
        else:
            st.error(f"[{res['status']}] {res['message']}")


def _render_review_tab(
    records_by_qid: dict[str, dict[str, Any]],
    filtered_df: pd.DataFrame,
    sources_map: dict[str, dict[str, Any]],
    reviewer_name: str,
) -> None:
    if filtered_df.empty:
        st.info("No test cases match the active filters.")
        return

    qids = [str(q) for q in filtered_df["question_id"].tolist()]
    if "active_qid" not in st.session_state or st.session_state["active_qid"] not in qids:
        st.session_state["active_qid"] = qids[0]

    # Navigation Bar
    nav1, nav2, nav3, nav4 = st.columns([1, 1, 1.3, 4])
    cur_idx = qids.index(st.session_state["active_qid"])
    if nav1.button("Prev", width="stretch"):
        st.session_state["active_qid"] = qids[max(0, cur_idx - 1)]
        st.rerun()
    if nav2.button("Next", width="stretch"):
        st.session_state["active_qid"] = qids[min(len(qids) - 1, cur_idx + 1)]
        st.rerun()
    if nav3.button("Next Pending", width="stretch"):
        pend_df = filtered_df[~filtered_df["human_verification_status"].isin({"HUMAN_VERIFIED", "REJECTED"})]
        if not pend_df.empty:
            st.session_state["active_qid"] = str(pend_df.iloc[0]["question_id"])
            st.rerun()

    label_map = {
        str(r["question_id"]): (
            f"{r['question_id']} | {r['review_priority_tier']} | auto={r['automated_verification_status']} "
            f"| human={r['human_verification_status']} | {r['primary_category']}"
        )
        for _, r in filtered_df.iterrows()
    }
    selected_qid = nav4.selectbox(
        f"Filtered Cases ({len(qids)})",
        options=qids,
        index=cur_idx,
        format_func=lambda q: label_map.get(q, q),
        label_visibility="collapsed",
    )
    if selected_qid != st.session_state["active_qid"]:
        st.session_state["active_qid"] = selected_qid

    qid = st.session_state["active_qid"]
    rec = records_by_qid[qid]
    dec_row = filtered_df[filtered_df["question_id"] == qid].iloc[0].to_dict()

    # Header Metadata Strip
    st.markdown(f"### `{qid}` — `{rec.get('primary_category')}` (`{rec.get('question_type')}`)")
    m1, m2, m3, m4, m5, m6 = st.columns(6)
    m1.metric("Priority Tier", str(dec_row["review_priority_tier"]).split("_")[0])
    m2.metric("Difficulty", str(rec.get("difficulty") or ""))
    m3.metric("Language", str(rec.get("language") or ""))
    m4.metric("Expected Behavior", str(rec.get("expected_behavior") or ""))
    m5.metric("Auto Status", str(dec_row["automated_verification_status"]))
    m6.metric("Human Status", str(dec_row["human_verification_status"]))

    if dec_row.get("reviewer_name"):
        st.caption(
            f"Last decision: `{dec_row.get('human_decision')}` by **{dec_row.get('reviewer_name')}** at `{dec_row.get('reviewed_at')}`"
        )

    # Original vs Phase 4B Corrected Comparison
    if rec.get("phase4b_action") or rec.get("phase4a_original_answer"):
        with st.expander("Original vs Corrected / Replaced Comparison", expanded=True):
            st.info(f"**Phase 4B Action:** `{rec.get('phase4b_action')}` — {rec.get('phase4b_rationale', '')}")
            c_orig, c_new = st.columns(2)
            with c_orig:
                st.markdown("**Original (Phase 4A)**")
                st.text_area(
                    "Original Question",
                    value=str(rec.get("phase4a_original_question") or rec.get("question") or ""),
                    height=90,
                    disabled=True,
                    key=f"orig_q_{qid}",
                )
                st.text_area(
                    "Original Answer",
                    value=str(rec.get("phase4a_original_answer") or ""),
                    height=150,
                    disabled=True,
                    key=f"orig_a_{qid}",
                )
            with c_new:
                st.markdown("**Updated (Phase 4B)**")
                st.text_area(
                    "Updated Question",
                    value=str(rec.get("question") or ""),
                    height=90,
                    disabled=True,
                    key=f"new_q_{qid}",
                )
                st.text_area(
                    "Updated Answer",
                    value=str(rec.get("expected_answer") or ""),
                    height=150,
                    disabled=True,
                    key=f"new_a_{qid}",
                )

    # Active Question & Editable Expected Answer
    st.markdown("#### Ground-Truth Question & Answer")
    edited_q = st.text_area("Question", value=str(rec.get("question") or ""), height=85, key=f"edit_q_{qid}")
    edited_a = st.text_area("Expected Answer", value=str(rec.get("expected_answer") or ""), height=160, key=f"edit_a_{qid}")

    # Financial Values, Effective Dates, Required Points & Automated Findings
    st.markdown("#### Financial Values, Conditions & Automated Verification Findings")
    f_col1, f_col2 = st.columns(2)
    with f_col1:
        st.markdown("**Required Answer Points:**")
        for pt in rec.get("required_answer_points") or []:
            st.markdown(f"- {pt}")
        st.markdown(f"**Effective Date:** `{rec.get('effective_date') or 'None specified'}`")
        if rec.get("computed_deltas"):
            st.markdown(f"**Deterministic Calculations Verified:** `{', '.join(rec['computed_deltas'])}`")
        if rec.get("semantic_cluster_id"):
            st.markdown(
                f"**Semantic Cluster:** `{rec.get('semantic_cluster_id')}` "
                f"(Max Similarity: `{rec.get('max_similarity_to_other')}` peer `{rec.get('most_similar_qid') or '-'}`)"
            )
    with f_col2:
        st.markdown("**Automated Findings & Audit Notes:**")
        issues = rec.get("fact_check_issues") or []
        if not issues:
            st.success("Zero open deterministic factual/completeness defects.")
        else:
            for iss in issues:
                st.warning(f"[{str(iss.get('severity', '')).upper()}] `{iss.get('code')}`: {iss.get('detail')}")

    # Multi-Turn Conversation Details (if present)
    turns = rec.get("conversation_turns") or []
    if turns:
        st.markdown("#### Multi-Turn Conversation Scenario")
        for t in turns:
            with st.expander(f"Turn {t.get('turn_number')} — Expected Behavior: {t.get('expected_behavior')}", expanded=True):
                st.markdown(f"**User Query:** {t.get('user_query')}")
                st.markdown(f"**Expected Response:** {t.get('expected_response')}")
                if t.get("notes"):
                    st.caption(f"Notes: {t.get('notes')}")
                for tev in t.get("supporting_evidence") or []:
                    st.code(
                        f"[{tev.get('url_id')} | sec={tev.get('section_id')} | page={tev.get('page_number')} | tbl={tev.get('table_id')}]\n{tev.get('evidence_text')}",
                        language="text",
                    )

    # Supporting Evidence & Raw Source Viewer
    st.markdown("#### Supporting Evidence & Original HTML/PDF Source Inspection")
    evs = rec.get("supporting_evidence") or []
    if not evs:
        st.caption("No supporting_evidence citations attached (e.g. out-of-scope / adversarial refusal case).")
    for idx, ev in enumerate(evs, start=1):
        uid = str(ev.get("url_id") or "")
        src_obj = sources_map.get(uid, {})
        raw_rel = str(src_obj.get("raw_file_path") or "")
        page_num = ev.get("page_number")
        title_str = (
            f"Evidence #{idx}: {uid} | sec={ev.get('section_id')} | "
            f"tbl={ev.get('table_id')} ({ev.get('table_row_reference')}) | pdf_page={page_num}"
        )
        with st.expander(title_str, expanded=True):
            st.markdown(f"**Source URL:** {ev.get('source_url')}")
            st.markdown(
                f"**Raw File:** `{raw_rel or 'N/A'}` | **Source Hash:** `{str(ev.get('source_content_hash') or '')[:16]}...`"
            )
            st.code(str(ev.get("evidence_text") or ""), language="text")
            if raw_rel:
                with st.expander(f"View Original Downloaded Raw File ({raw_rel})", expanded=False):
                    raw_txt = _read_raw_source_preview(str(EVAL_ROOT), raw_rel, page_number=page_num)
                    st.text_area(
                        f"Raw source preview ({uid})",
                        value=raw_txt,
                        height=240,
                        disabled=True,
                        key=f"raw_{qid}_{idx}_{uid}",
                    )

    # Reviewer Decision Action Bar
    st.divider()
    st.markdown("#### Record Independent Human Decision")
    notes_val = st.text_area(
        "Reviewer Notes (optional for approval, recommended for rejection/correction)",
        value=str(dec_row.get("reviewer_notes") or ""),
        height=70,
        key=f"rev_notes_{qid}",
    )

    b1, b2, b3, b4, b5 = st.columns(5)

    def _run_action(action_name: str, use_edits: bool = False) -> None:
        try:
            apply_review_action(
                EVAL_ROOT,
                question_id=qid,
                action=action_name,
                reviewer_name=reviewer_name,
                reviewer_notes=notes_val,
                edited_question=edited_q if use_edits else None,
                edited_expected_answer=edited_a if use_edits else None,
            )
            if cur_idx + 1 < len(qids):
                st.session_state["active_qid"] = qids[cur_idx + 1]
            st.success(f"Saved '{action_name}' for {qid}.")
            st.rerun()
        except Exception as exc:  # noqa: BLE001
            st.error(str(exc))

    if b1.button("Approve (HUMAN_VERIFIED)", type="primary", width="stretch"):
        _run_action("approve", use_edits=False)
    if b2.button("Edit & Approve", width="stretch"):
        _run_action("edit_and_approve", use_edits=True)
    if b3.button("Request Correction", width="stretch"):
        _run_action("request_correction", use_edits=False)
    if b4.button("Reject", width="stretch"):
        _run_action("reject", use_edits=False)
    if b5.button("Skip", width="stretch"):
        _run_action("skip", use_edits=False)


def main() -> None:
    st.set_page_config(page_title="AUreka Ground-Truth Review Workbench", layout="wide")
    st.title("AUreka Ground-Truth Correction & Independent Human Review")
    st.caption(
        "Standalone Phase 4B Verification Workbench — Human sign-offs persist to `data/benchmark/reviewer_decisions.csv` "
        "and invalidate automatically if any question, answer, or evidence changes."
    )

    records, dec_df, summary = sync_review_store(EVAL_ROOT)
    records_by_qid = {str(r["question_id"]): r for r in records}
    sources_map = _load_approved_sources_map(str(EVAL_ROOT))

    with st.sidebar:
        st.header("Reviewer Identity")
        reviewer_name = st.text_input(
            "Independent Reviewer Name",
            key="reviewer_name_input",
            placeholder="e.g., Priya Sharma",
            help="Required before recording Approve, Edit & Approve, Reject, or Request Correction.",
        )
        st.caption("Automated checks / Gemini never grant HUMAN_VERIFIED status.")
        st.divider()
        st.header("Filters")

        priorities = ["All"] + sorted({str(v) for v in dec_df["review_priority_tier"].tolist()})
        priority_filter = st.selectbox("Priority Tier", priorities)

        statuses = ["All", "AUTO_PASS", "NEEDS_REVIEW", "CORRECTION_REQUIRED", "HUMAN_VERIFIED", "REJECTED", "INVALIDATED_NEEDS_RE_REVIEW"]
        status_filter = st.selectbox("Verification Status", statuses)

        cats = ["All"] + sorted({str(v) for v in dec_df["primary_category"].tolist()})
        cat_filter = st.selectbox("Banking Category", cats)

        qtypes = ["All"] + sorted({str(v) for v in dec_df["question_type"].tolist()})
        qtype_filter = st.selectbox("Question Type", qtypes)

        langs = ["All"] + sorted({str(v) for v in dec_df["language"].tolist()})
        lang_filter = st.selectbox("Language", langs)

        financial_only = st.checkbox("Financial Inconsistency / Adjusted Only", value=False)
        pending_only = st.checkbox("Pending Review Only", value=False)
        search_q = st.text_input("Search QID or Keyword", value="")
        allow_partial = st.checkbox("Allow partial-verified finalization test", value=False)

    filtered_df = _filter_dataframe(
        dec_df=dec_df,
        records_by_qid=records_by_qid,
        priority_filter=priority_filter,
        status_filter=status_filter,
        category_filter=cat_filter,
        qtype_filter=qtype_filter,
        lang_filter=lang_filter,
        financial_only=financial_only,
        pending_only=pending_only,
        search_query=search_q,
    )

    tab_review, tab_progress = st.tabs([f"Case Review ({len(filtered_df)})", "Progress & Coverage Dashboard"])
    with tab_progress:
        _render_progress_tab(summary, allow_partial=allow_partial)
    with tab_review:
        _render_review_tab(records_by_qid, filtered_df, sources_map, reviewer_name=reviewer_name)


if __name__ == "__main__":
    main()
