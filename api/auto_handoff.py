"""Post-turn auto-handoff helpers for Hermes WebUI metadata-only threads."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from api.config import LOCK, SESSIONS, SESSIONS_MAX
from api.models import Session, all_sessions, new_session
from api.thread_handoffs import write_handoff_capsule


def _truthy(value: Any) -> bool:
    return value is True or str(value).strip().lower() in {"1", "true", "yes", "on"}


def _message_count(session) -> int:
    messages = getattr(session, "messages", None)
    return len(messages) if isinstance(messages, list) else 0


def _pressure(session) -> float:
    try:
        last_prompt_tokens = float(getattr(session, "last_prompt_tokens", 0) or 0)
        context_length = float(getattr(session, "context_length", 0) or 0)
    except (TypeError, ValueError):
        return 0.0
    if context_length <= 0:
        return 0.0
    return last_prompt_tokens / context_length


def _already_handed_off(session) -> bool:
    if getattr(session, "auto_handoff_target_session_id", None):
        return True
    if getattr(session, "auto_handoff_from_session_id", None):
        return True
    return False


def _recent_assistant_summary(session, *, limit: int = 1200) -> str:
    for message in reversed(getattr(session, "messages", []) or []):
        if not isinstance(message, dict) or message.get("role") != "assistant":
            continue
        content = message.get("content", "")
        if isinstance(content, list):
            parts = []
            for part in content:
                if isinstance(part, dict):
                    text = part.get("text") or part.get("content")
                    if text:
                        parts.append(str(text))
            text = "\n".join(parts)
        else:
            text = str(content or "")
        text = " ".join(text.split())
        if text:
            return text[:limit]
    return ""


def _current_goal(session) -> str:
    for message in getattr(session, "messages", []) or []:
        if isinstance(message, dict) and message.get("role") == "user":
            text = str(message.get("content") or "").strip()
            if text:
                return text[:600]
    return getattr(session, "title", "") or "Continue this WebUI thread."


def _safe_workspace(session) -> Path:
    try:
        return Path(getattr(session, "workspace", "") or Path.home()).expanduser().resolve()
    except Exception:
        return Path.home().resolve()


def maybe_create_auto_handoff(session, *, settings: dict | None = None, mode: str | None = None) -> dict:
    """Create a fresh linked metadata-only session plus capsule when thresholds fire.

    The helper runs only after an assistant turn has completed. It never copies
    prior messages into the new session and never uses fork lineage.
    """
    settings = settings or {}
    if not _truthy(settings.get("auto_handoff_enabled")):
        return {"created": False, "reason": "disabled"}
    handoff_mode = str(mode or settings.get("auto_handoff_mode") or "ask").strip().lower()
    if handoff_mode not in {"ask", "auto"}:
        handoff_mode = "ask"
    try:
        min_messages = int(settings.get("auto_handoff_min_messages", 8))
    except (TypeError, ValueError):
        min_messages = 8
    try:
        threshold = float(settings.get("auto_handoff_context_threshold", 0.85))
    except (TypeError, ValueError):
        threshold = 0.85
    threshold = max(0.10, min(1.00, threshold))

    if _message_count(session) < min_messages:
        return {"created": False, "reason": "below_min_messages"}
    if _pressure(session) < threshold:
        return {"created": False, "reason": "below_threshold"}
    if _already_handed_off(session):
        return {
            "created": False,
            "reason": "already_handed_off",
            "new_session_id": getattr(session, "auto_handoff_target_session_id", None),
            "handoff_path": getattr(session, "auto_handoff_handoff_path", None),
            "thread_id": getattr(session, "thread_id", None),
            "mode": handoff_mode,
        }

    from api import session_threads

    source = session
    threads = session_threads.load_threads()
    thread = None
    if getattr(source, "thread_id", None):
        thread = session_threads.find_thread(threads, source.thread_id)
    if not thread:
        thread = session_threads.create_thread_for_session(
            source,
            title=getattr(source, "title", None) or "Auto handoff thread",
            project_id=getattr(source, "project_id", None),
            thread_id=getattr(source, "thread_id", None),
        )
        threads.append(thread)

    target = new_session(
        workspace=getattr(source, "workspace", None),
        model=getattr(source, "model", None),
        model_provider=getattr(source, "model_provider", None),
        profile=getattr(source, "profile", None),
        project_id=getattr(source, "project_id", None),
    )
    target.title = getattr(source, "title", None) or target.title
    target.messages = []
    target.tool_calls = []
    target.enabled_toolsets = getattr(source, "enabled_toolsets", None)
    target.parent_session_id = None
    target.session_source = None

    rows = all_sessions()
    session_threads.append_session_to_thread(
        target,
        thread,
        prev_session_id=source.session_id,
        session_rows=rows,
        link_type="auto_handoff",
    )
    ordered = session_threads.resequence_sessions([source, target])
    if ordered:
        thread["root_session_id"] = ordered[0].session_id
        thread["latest_session_id"] = ordered[-1].session_id
        thread["updated_at"] = time.time()

    capsule = write_handoff_capsule(
        workspace=_safe_workspace(source),
        thread_id=thread["thread_id"],
        previous_session_id=source.session_id,
        new_session_id=target.session_id,
        current_goal=_current_goal(source),
        files_touched=[],
        decisions=["Use metadata-only linked chats", "No transcript was carried over"],
        tests_run=[],
        blockers=[],
        next_action="Continue this thread from the handoff capsule and current repo/workspace state.",
        recent_assistant_summary=_recent_assistant_summary(source),
    )
    handoff_path = capsule.get("latest_path")
    created_at = time.time()
    source.auto_handoff_target_session_id = target.session_id
    source.auto_handoff_created_at = created_at
    source.auto_handoff_handoff_path = handoff_path
    target.auto_handoff_from_session_id = source.session_id
    target.auto_handoff_created_at = created_at
    target.auto_handoff_handoff_path = handoff_path

    # Persist source, target, and thread metadata. The target is deliberately
    # saved with messages=[] so reload/navigation can open the fresh linked chat.
    source.save(touch_updated_at=False)
    target.save(touch_updated_at=False)
    session_threads.save_threads(threads)
    with LOCK:
        SESSIONS[target.session_id] = target
        SESSIONS.move_to_end(target.session_id)
        while len(SESSIONS) > SESSIONS_MAX:
            SESSIONS.popitem(last=False)

    return {
        "created": True,
        "mode": handoff_mode,
        "event": "auto_handoff_created" if handoff_mode == "auto" else "auto_handoff_ready",
        "session_id": source.session_id,
        "new_session_id": target.session_id,
        "target_session_id": target.session_id,
        "thread_id": thread["thread_id"],
        "handoff_path": handoff_path,
        "message": "Continue this thread from the handoff capsule. No transcript was carried over.",
    }
