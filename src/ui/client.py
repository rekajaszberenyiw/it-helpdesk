"""Backend API client — all HTTP calls to the FastAPI backend."""

from typing import Any

import requests

from src.ui.config import BACKEND_URL


class APIClient:
    """Centralized API client for all backend HTTP calls."""

    def health_check(self) -> bool:
        """Check if the FastAPI backend is reachable."""
        try:
            resp = requests.get(f"{BACKEND_URL}/health", timeout=3)
            return resp.status_code == 200
        except requests.RequestException:
            return False

    # ── Auth ──────────────────────────────────────────────────────────────

    def login(self, username: str, password: str) -> dict[str, Any] | None:
        """Authenticate against the backend API."""
        try:
            resp = requests.post(
                f"{BACKEND_URL}/api/v1/auth/login",
                json={"username": username, "password": password},
                timeout=10,
            )
            if resp.status_code == 200:
                return resp.json()
        except requests.RequestException:
            pass
        return None

    # ── Chat ──────────────────────────────────────────────────────────────

    def get_chat_history(self, thread_id: str, user_id: str) -> list[dict[str, Any]]:
        """GET /api/v1/chat/history/{thread_id} — fetch conversation history."""
        try:
            resp = requests.get(
                f"{BACKEND_URL}/api/v1/chat/history/{thread_id}",
                headers={"X-User-ID": user_id},
                timeout=10,
            )
            if resp.status_code == 200:
                data = resp.json()
                messages = data.get("messages", [])
                # Convert from memory models to simple dicts
                result = []
                for m in messages:
                    if hasattr(m, "model_dump"):
                        m = m.model_dump()
                    result.append(
                        {
                            "role": m.get("role", "assistant"),
                            "content": m.get("content", m.get("message", "")),
                        }
                    )
                return result
        except requests.RequestException:
            pass
        return []

    # ── Approvals ─────────────────────────────────────────────────────────

    def get_pending_approvals(self) -> list[dict[str, Any]]:
        """GET /api/v1/approvals/pending for every user (admin dashboard)."""
        resp = requests.get(
            f"{BACKEND_URL}/api/v1/approvals/pending",
            params={"all_users": "true"},
            timeout=10,
        )
        if resp.status_code == 404:
            return []
        resp.raise_for_status()
        return resp.json()

    def decide_approval(
        self,
        action_id: str,
        status: str,
        modifications: dict[str, Any] | None = None,
        feedback: str = "",
        resume_workflow: bool = True,
    ) -> dict[str, Any]:
        """POST /api/v1/approvals/decide."""
        resp = requests.post(
            f"{BACKEND_URL}/api/v1/approvals/decide",
            json={
                "action_id": action_id,
                "status": status,
                "modifications": modifications or {},
                "feedback": feedback,
                "resume_workflow": resume_workflow,
            },
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json()

    # ── Ingestion ─────────────────────────────────────────────────────────

    def ingest_document(self, file_name: str, file_content: bytes) -> dict[str, Any]:
        """Upload document bytes to the backend for ingestion."""
        resp = requests.post(
            f"{BACKEND_URL}/api/v1/ingest/document",
            files={"file": (file_name, file_content)},
            timeout=120,
        )
        resp.raise_for_status()
        return resp.json()

    def get_knowledge_base_stats(self) -> dict[str, int]:
        """Get knowledge-base statistics from the backend API."""
        resp = requests.get(f"{BACKEND_URL}/api/v1/ingest/stats", timeout=10)
        resp.raise_for_status()
        return resp.json()


# Singleton instance
api = APIClient()
