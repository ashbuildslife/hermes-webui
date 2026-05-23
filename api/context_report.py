"""Safe context/tool-bloat reporting helpers for Hermes WebUI."""
from __future__ import annotations

import json
from typing import Any


def _to_int(value) -> int:
    try:
        parsed = int(value or 0)
    except (TypeError, ValueError):
        return 0
    return parsed if parsed > 0 else 0


def _pct(numerator: int, denominator: int) -> float:
    if not denominator:
        return 0.0
    return round((float(numerator) / float(denominator)) * 100.0, 1)


def _estimate_schema_tokens(schema: dict[str, Any]) -> int:
    try:
        encoded = json.dumps(schema, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    except Exception:
        encoded = str(schema)
    # Cheap, deterministic rough estimate. Good enough for UI pressure signals.
    return max(1, int(round(len(encoded) / 4)))


def _tool_name(schema: dict[str, Any]) -> str:
    if not isinstance(schema, dict):
        return "unknown"
    fn = schema.get("function")
    if isinstance(fn, dict) and fn.get("name"):
        return str(fn.get("name"))[:120]
    if schema.get("name"):
        return str(schema.get("name"))[:120]
    return "unknown"


def _load_tool_schemas(enabled_toolsets):
    try:
        from model_tools import get_tool_definitions
        return get_tool_definitions(enabled_toolsets=enabled_toolsets, quiet_mode=True)
    except Exception:
        return []


def build_context_report(session, *, include_top: int = 8) -> dict[str, Any]:
    """Build a bounded non-secret context/tool pressure report for one session.

    This reports counts and estimates only. It never returns raw tool schemas,
    messages, tool calls, env vars, or transcript contents.
    """
    context_length = _to_int(getattr(session, "context_length", 0))
    threshold_tokens = _to_int(getattr(session, "threshold_tokens", 0))
    last_prompt_tokens = _to_int(getattr(session, "last_prompt_tokens", 0))
    enabled_toolsets = getattr(session, "enabled_toolsets", None)
    if isinstance(enabled_toolsets, list):
        active_enabled_toolsets = [str(t) for t in enabled_toolsets if str(t).strip()]
        schema_toolsets = active_enabled_toolsets
    else:
        active_enabled_toolsets = None
        schema_toolsets = None

    schemas = _load_tool_schemas(schema_toolsets)
    contributors = []
    total_estimate = 0
    for schema in schemas:
        if not isinstance(schema, dict):
            continue
        tokens = _estimate_schema_tokens(schema)
        total_estimate += tokens
        contributors.append({"name": _tool_name(schema), "tokens_estimate": tokens})
    contributors.sort(key=lambda item: item.get("tokens_estimate", 0), reverse=True)

    report = {
        "session_id": getattr(session, "session_id", None),
        "context_length": context_length,
        "threshold_tokens": threshold_tokens,
        "last_prompt_tokens": last_prompt_tokens,
        "context_pressure_pct": _pct(last_prompt_tokens, context_length),
        "threshold_pressure_pct": _pct(last_prompt_tokens, threshold_tokens),
        "active_enabled_toolsets": active_enabled_toolsets,
        "active_tool_count": len(schemas),
        "tool_schema_tokens_estimate": total_estimate,
        "top_schema_contributors": contributors[: max(0, int(include_top or 0))],
    }
    return report
