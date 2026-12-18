"""Phase 5 - Isolated Session Management for Single-Turn and Multi-Turn RAG Evaluation."""

from __future__ import annotations

import uuid


class SessionManager:
    """Guarantees isolated per-test-case session IDs while keeping multi-turn continuity within a case."""

    def __init__(self, evaluation_run_id: str) -> None:
        self.evaluation_run_id = evaluation_run_id
        self._case_sessions: dict[str, str] = {}

    def get_or_create_session(self, question_id: str, dataset_split: str) -> str:
        """Create (or return) a strictly isolated session_id scoped to a single question_id."""
        if question_id in self._case_sessions:
            return self._case_sessions[question_id]
        short_hex = uuid.uuid4().hex[:10]
        safe_split = "".join(ch for ch in dataset_split if ch.isalnum() or ch in {"_", "-"})
        safe_qid = "".join(ch for ch in question_id if ch.isalnum() or ch in {"_", "-"})
        session_id = f"aura_eval_{safe_split}_{safe_qid}_{short_hex}"
        self._case_sessions[question_id] = session_id
        return session_id

    def update_session_if_returned(self, question_id: str, returned_session_id: str | None) -> str:
        """Adopt backend-returned session_id for subsequent turns of the same case only."""
        current = self._case_sessions[question_id]
        cleaned = (returned_session_id or "").strip()
        if cleaned:
            self._case_sessions[question_id] = cleaned
            return cleaned
        return current

    def active_session_count(self) -> int:
        return len(self._case_sessions)
