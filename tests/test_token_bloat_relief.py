"""Token/context-bloat relief tests for long WebUI builds.

These tests cover the v1 product layer on top of metadata-only Conversation
Threads: bounded handoff capsules, post-turn auto-handoff helpers, context/tool
schema observability, and named per-chat tool presets.
"""
import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from api.config import SESSION_DIR
from api.models import Session


def _request_json(method, base_url, path, body=None):
    payload = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        base_url + path,
        data=payload,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            raw = response.read().decode("utf-8")
            return response.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            payload = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            payload = {"raw": raw}
        return exc.code, payload


def _post(base_url, path, body=None):
    return _request_json("POST", base_url, path, body or {})


def _get(base_url, path, params=None):
    if params:
        path = path + "?" + urllib.parse.urlencode(params)
    return _request_json("GET", base_url, path)


def _create_session(cleanup_test_sessions, *, title="Bloat relief", messages=None, **kwargs):
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    session = Session(
        title=title,
        profile="default",
        messages=messages if messages is not None else [
            {"role": "user", "content": "please build the feature"},
            {"role": "assistant", "content": "progress: wrote tests"},
        ],
        **kwargs,
    )
    session.save()
    cleanup_test_sessions.append(session.session_id)
    return session


def test_context_report_endpoint_includes_pressure_and_tool_schema_overhead(base_url, cleanup_test_sessions):
    session = _create_session(
        cleanup_test_sessions,
        title="Context report source",
        context_length=1000,
        threshold_tokens=850,
        last_prompt_tokens=425,
        enabled_toolsets=["file", "terminal"],
    )

    status, payload = _get(base_url, "/api/session/context-report", {"session_id": session.session_id})

    assert status == 200, payload
    assert payload["session_id"] == session.session_id
    assert payload["context_length"] == 1000
    assert payload["threshold_tokens"] == 850
    assert payload["last_prompt_tokens"] == 425
    assert payload["context_pressure_pct"] == 42.5
    assert payload["threshold_pressure_pct"] == 50.0
    assert payload["active_enabled_toolsets"] == ["file", "terminal"]
    assert payload["active_tool_count"] >= 1
    assert payload["tool_schema_tokens_estimate"] >= 0
    assert isinstance(payload["top_schema_contributors"], list)
    assert "parameters" not in json.dumps(payload["top_schema_contributors"]).lower()


def test_handoff_capsule_writes_bounded_latest_without_transcripts(tmp_path):
    from api.thread_handoffs import write_handoff_capsule

    result = write_handoff_capsule(
        workspace=tmp_path,
        thread_id="thread capsule / unsafe",
        previous_session_id="prev123",
        new_session_id="new456",
        current_goal="Build token relief without carrying transcripts.",
        files_touched=["api/routes.py", "static/ui.js"],
        decisions=["Use metadata-only threads", "Carry only a handoff capsule"],
        tests_run=["pytest tests/test_token_bloat_relief.py -q"],
        blockers=["none"],
        next_action="Run targeted tests and deep health.",
        recent_assistant_summary="Short status only, not the transcript.",
        unsafe_notes={
            "messages": [{"role": "user", "content": "FULL TRANSCRIPT MUST NOT APPEAR"}],
            "tool_calls": ["raw tool log must not appear"],
            "api_key": "sk-secret-must-not-appear",
        },
        max_bytes=4096,
    )

    latest = Path(result["latest_path"])
    timestamped = Path(result["timestamped_path"])
    assert latest.exists()
    assert timestamped.exists()
    text = latest.read_text(encoding="utf-8")
    assert len(text.encode("utf-8")) <= 4096
    assert "Build token relief" in text
    assert "Previous session id: prev123" in text
    assert "New session id: new456" in text
    assert "No transcript was carried over" in text
    forbidden = text.lower()
    assert "full transcript must not appear" not in forbidden
    assert "raw tool log" not in forbidden
    assert "sk-secret" not in forbidden
    assert "messages" not in forbidden
    assert "tool_calls" not in forbidden


def test_auto_handoff_helper_creates_linked_empty_session_and_capsule(cleanup_test_sessions, tmp_path):
    from api.auto_handoff import maybe_create_auto_handoff

    session = _create_session(
        cleanup_test_sessions,
        title="Needs handoff",
        workspace=str(tmp_path),
        messages=[
            {"role": "user", "content": "start"},
            {"role": "assistant", "content": "working"},
            {"role": "user", "content": "continue"},
            {"role": "assistant", "content": "next action: add tests"},
            {"role": "user", "content": "more"},
            {"role": "assistant", "content": "status: implementation ongoing"},
            {"role": "user", "content": "more"},
            {"role": "assistant", "content": "status: handoff needed"},
        ],
        context_length=1000,
        threshold_tokens=850,
        last_prompt_tokens=900,
    )

    result = maybe_create_auto_handoff(
        session,
        settings={
            "auto_handoff_enabled": True,
            "auto_handoff_mode": "ask",
            "auto_handoff_context_threshold": 0.85,
            "auto_handoff_min_messages": 8,
            "handoff_helper_mode": "deterministic",
        },
        mode="ask",
    )

    assert result["created"] is True
    assert result["mode"] == "ask"
    new_session = Session.load(result["new_session_id"])
    assert new_session is not None
    cleanup_test_sessions.append(new_session.session_id)
    assert new_session.messages == []
    assert new_session.thread_id == result["thread_id"]
    assert new_session.thread_prev_session_id == session.session_id
    assert new_session.thread_link_type == "auto_handoff"
    assert new_session.parent_session_id is None
    assert new_session.session_source != "fork"
    assert Path(result["handoff_path"]).exists()
    capsule = Path(result["handoff_path"]).read_text(encoding="utf-8")
    assert "No transcript was carried over" in capsule


def test_toolset_presets_endpoint_and_new_session_preset(base_url, cleanup_test_sessions):
    status, presets_payload = _get(base_url, "/api/toolsets/presets")
    assert status == 200, presets_payload
    presets = {preset["id"]: preset for preset in presets_payload["presets"]}
    assert presets["global"]["toolsets"] is None
    assert presets["lean-build"]["toolsets"] == [
        "file", "terminal", "code_execution", "skills", "todo", "memory", "session_search", "delegation"
    ]
    assert presets["browser-qa"]["toolsets"] == ["browser", "web", "file", "terminal", "skills", "todo"]

    status, created_payload = _post(base_url, "/api/session/new", {"toolset_preset": "lean-build"})
    assert status == 200, created_payload
    created = created_payload["session"]
    cleanup_test_sessions.append(created["session_id"])
    assert created["enabled_toolsets"] == presets["lean-build"]["toolsets"]

    status, global_payload = _post(base_url, "/api/session/new", {"toolset_preset": "global"})
    assert status == 200, global_payload
    cleanup_test_sessions.append(global_payload["session"]["session_id"])
    assert global_payload["session"].get("enabled_toolsets") is None


def test_invalid_toolset_preset_or_toolset_name_is_rejected(base_url):
    status, payload = _post(base_url, "/api/session/new", {"toolset_preset": "missing-preset"})
    assert status == 400
    assert "toolset_preset" in json.dumps(payload)

    status, payload = _post(base_url, "/api/session/new", {"enabled_toolsets": ["not-a-real-toolset"]})
    assert status == 400
    assert "not-a-real-toolset" in json.dumps(payload)
