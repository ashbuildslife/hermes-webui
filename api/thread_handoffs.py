"""Bounded handoff capsule writer for metadata-only WebUI threads."""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Iterable

_FORBIDDEN_KEYS = {"messages", "transcript", "context_messages", "tool_calls"}
_SENSITIVE_RE = re.compile(
    r"(api[_-]?key|access[_-]?token|refresh[_-]?token|bearer\s+token|secret|password|cookie|oauth|auth\.json|\.env)",
    re.I,
)
_SAFE_ID_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def _safe_thread_id(thread_id: str) -> str:
    safe = _SAFE_ID_RE.sub("-", str(thread_id or "thread")).strip(".-_")
    return safe[:80] or "thread"


def _clean_text(value, *, limit: int = 800) -> str:
    text = str(value or "").replace("\r", "").strip()
    if not text:
        return ""
    if _SENSITIVE_RE.search(text):
        return "[redacted]"
    text = re.sub(r"[ \t]+", " ", text)
    return text[:limit]


def _clean_items(items: Iterable, *, limit: int = 12, item_limit: int = 220) -> list[str]:
    if not items:
        return []
    cleaned: list[str] = []
    for item in list(items)[:limit]:
        text = _clean_text(item, limit=item_limit)
        if text and text != "[redacted]" and text not in cleaned:
            cleaned.append(text)
    return cleaned


def _drop_unsafe_notes(value) -> list[str]:
    """Best-effort sanitizer for optional metadata.

    We intentionally ignore transcript-shaped keys entirely and redact sensitive
    fields instead of serializing arbitrary objects.
    """
    if not isinstance(value, dict):
        return []
    notes = []
    for key, raw in value.items():
        key_text = str(key or "").strip()
        if not key_text or key_text.lower() in _FORBIDDEN_KEYS:
            continue
        if _SENSITIVE_RE.search(key_text):
            notes.append(f"{key_text}: [redacted]")
            continue
        text = _clean_text(raw, limit=220)
        if text and text != "[redacted]":
            notes.append(f"{key_text}: {text}")
    return notes[:8]


def _section(title: str, items: list[str], *, empty: str = "None recorded.") -> list[str]:
    lines = [f"## {title}"]
    if items:
        lines.extend(f"- {item}" for item in items)
    else:
        lines.append(f"- {empty}")
    lines.append("")
    return lines


def _fit_to_limit(text: str, max_bytes: int) -> str:
    max_bytes = max(1024, int(max_bytes or 8192))
    data = text.encode("utf-8")
    if len(data) <= max_bytes:
        return text
    suffix = "\n\n> Capsule truncated to fit the configured size cap. Read repo state, not prior chat transcript.\n"
    suffix_bytes = suffix.encode("utf-8")
    target = max(0, max_bytes - len(suffix_bytes))
    trimmed = data[:target].decode("utf-8", errors="ignore").rstrip()
    return trimmed + suffix


def write_handoff_capsule(
    *,
    workspace,
    thread_id: str,
    previous_session_id: str,
    new_session_id: str | None = None,
    current_goal: str = "",
    files_touched=None,
    decisions=None,
    tests_run=None,
    blockers=None,
    next_action: str = "",
    recent_assistant_summary: str = "",
    unsafe_notes=None,
    max_bytes: int = 12_000,
) -> dict:
    """Write latest and timestamped markdown handoff capsules under workspace.

    The capsule is deliberately small and structured. It carries a status note
    only, not a transcript or raw tool output.
    """
    workspace_path = Path(workspace).expanduser().resolve()
    safe_id = _safe_thread_id(thread_id)
    capsule_dir = workspace_path / ".hermes" / "thread-handoffs" / safe_id
    capsule_dir.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    latest_path = capsule_dir / "latest.md"
    timestamped_path = capsule_dir / f"{ts}.md"

    lines = [
        "# WebUI Thread Handoff Capsule",
        "",
        "> No transcript was carried over. This file is a tiny status capsule for a fresh linked chat.",
        "",
        "## Identifiers",
        f"- Thread id: {_clean_text(thread_id, limit=120) or safe_id}",
        f"- Previous session id: {_clean_text(previous_session_id, limit=120) or 'unknown'}",
        f"- New session id: {_clean_text(new_session_id, limit=120) or 'not created yet'}",
        "",
        "## Current goal",
        f"- {_clean_text(current_goal, limit=600) or 'Continue the active workstream from repo state and this capsule.'}",
        "",
    ]
    lines.extend(_section("Files touched or likely relevant", _clean_items(files_touched, item_limit=240)))
    lines.extend(_section("Decisions", _clean_items(decisions, item_limit=260)))
    lines.extend(_section("Tests/checks run", _clean_items(tests_run, item_limit=260)))
    lines.extend(_section("Blockers", _clean_items(blockers, item_limit=260)))
    lines.extend(_section("Next exact action", [_clean_text(next_action, limit=500)] if _clean_text(next_action, limit=500) else []))
    summary = _clean_text(recent_assistant_summary, limit=1200)
    if summary and summary != "[redacted]":
        lines.extend(_section("Recent visible status", [summary]))
    sanitized_notes = _drop_unsafe_notes(unsafe_notes)
    if sanitized_notes:
        lines.extend(_section("Extra bounded metadata", sanitized_notes))
    lines.extend([
        "## Safety note",
        "- Read only this capsule and the current repo/workspace state unless Ash explicitly asks to import prior chat history.",
        "- Do not copy execution logs, credentials, cookies, auth files, or environment files into the next prompt.",
        "",
    ])

    content = _fit_to_limit("\n".join(lines), max_bytes)
    latest_path.write_text(content, encoding="utf-8")
    timestamped_path.write_text(content, encoding="utf-8")
    return {
        "latest_path": str(latest_path),
        "timestamped_path": str(timestamped_path),
        "bytes": len(content.encode("utf-8")),
    }
