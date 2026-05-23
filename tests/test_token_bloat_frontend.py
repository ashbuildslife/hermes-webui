from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SESSIONS_JS = (ROOT / "static" / "sessions.js").read_text(encoding="utf-8")
UI_JS = (ROOT / "static" / "ui.js").read_text(encoding="utf-8")
PANELS_JS = (ROOT / "static" / "panels.js").read_text(encoding="utf-8")
I18N_JS = (ROOT / "static" / "i18n.js").read_text(encoding="utf-8")
STYLE_CSS = (ROOT / "static" / "style.css").read_text(encoding="utf-8")


def test_new_chat_can_pass_selected_toolset_preset():
    assert "toolset_preset" in SESSIONS_JS
    assert "default_toolset_preset" in SESSIONS_JS or "default_toolset_preset" in PANELS_JS
    assert "/api/toolsets/presets" in UI_JS or "/api/toolsets/presets" in PANELS_JS
    assert "lean-build" in UI_JS or "lean-build" in I18N_JS


def test_ui_exposes_tool_presets_and_schema_bloat_warning_copy():
    assert "toolset-preset" in UI_JS or "toolset-preset" in STYLE_CSS
    assert "Lean Build" in I18N_JS
    assert "Browser QA" in I18N_JS
    assert "Safe Planning" in I18N_JS
    assert "schema overhead" in I18N_JS.lower() or "tool schema" in I18N_JS.lower()


def test_auto_handoff_event_handling_and_no_transcript_copy_are_visible():
    combined = "\n".join([SESSIONS_JS, UI_JS])
    assert "auto_handoff_ready" in combined or "auto_handoff_created" in combined
    assert "handoff_path" in combined
    assert "No transcript was carried over" in I18N_JS
    assert "Continue this thread from the handoff capsule" in combined
    assert "loadSession" in combined


def test_context_report_ui_surface_exists():
    combined = "\n".join([UI_JS, PANELS_JS, STYLE_CSS, I18N_JS])
    assert "/api/session/context-report" in combined
    assert "context-pressure" in combined or "context_pressure" in combined
    assert "tool_schema_tokens_estimate" in combined
    assert "top_schema_contributors" in combined
