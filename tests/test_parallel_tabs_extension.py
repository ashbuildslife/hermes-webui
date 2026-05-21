"""Regression tests for the local parallel-tabs WebUI extension.

The extension is deployed outside the repository under the configured WebUI
extension directory, but its contract is important enough to lock with static
checks here. It must reduce auxiliary SSE pressure and guard duplicate
same-session tabs without limiting different-session parallel work.
"""
import os
from pathlib import Path

import pytest


EXT = Path(
    os.environ.get(
        "HERMES_PARALLEL_TABS_EXTENSION",
        "/home/hermes/.hermes/webui-extension/parallel-tabs.js",
    )
)
WEBUI_ENV = Path(__file__).resolve().parents[1] / ".env"
pytestmark = pytest.mark.skipif(
    not EXT.exists(),
    reason="local parallel-tabs extension is not installed in this checkout",
)


def _read_ext() -> str:
    assert EXT.exists(), f"parallel-tabs extension missing at {EXT}"
    return EXT.read_text(encoding="utf-8")


def test_parallel_tabs_extension_file_exists_and_exports_debug_handle():
    src = _read_ext()
    assert "window.__hermesParallelTabs" in src
    assert "handle.status = status" in src
    assert "tabId" in src
    assert "amOwner" in src
    assert "isSpectator" in src


def test_parallel_tabs_wraps_eventsource_and_preserves_native_reference():
    src = _read_ext()
    assert "NativeEventSource" in src
    assert "window.EventSource" in src
    assert "shouldSuppressEventSource" in src


def test_parallel_tabs_suppresses_only_auxiliary_prompt_sse_by_default():
    src = _read_ext()
    assert "api/approval/stream" in src
    assert "api/clarify/stream" in src
    assert "auxiliary prompt SSE disabled" in src
    assert "auxiliaryPromptSSEEnabled" in src
    assert "hermes-enable-aux-prompt-sse" in src
    assert "return !auxiliaryPromptSSEEnabled()" in src
    assert "api/chat/stream" in src, "chat stream handling must be explicit"
    assert "allowOwnerChatStream" in src, "owner chat streams must stay allowed"


def test_parallel_tabs_uses_broadcastchannel_and_localstorage_ownership():
    src = _read_ext()
    assert "BroadcastChannel" in src
    assert "hermes-parallel-tabs" in src
    assert "localStorage" in src
    assert "ownerKey" in src
    assert "heartbeat" in src.lower()
    assert "STALE_AFTER_MS" in src
    assert "ownerSession && ownerSession !== sessionId" in src
    assert "age < -STALE_AFTER_MS" in src


def test_parallel_tabs_session_detection_prefers_webui_session_state():
    src = _read_ext()
    assert "currentSessionId" in src
    assert "window.S" in src
    assert "session_id" in src
    assert "/session/" in src
    assert "hermes-webui-session" in src


def test_parallel_tabs_blocks_chat_start_only_for_spectator_tabs():
    src = _read_ext()
    assert "nativeFetch" in src
    assert "/api/chat/start" in src
    assert "requestMethod(input, init) !== \"POST\"" in src
    assert "pathname.endsWith(\"/api/chat/start\")" in src
    assert "isSpectator" in src
    assert "new Response" in src
    assert "409" in src
    assert "same session is active in another tab" in src


def test_parallel_tabs_creates_takeover_banner_without_html_injection():
    src = _read_ext()
    assert "hermes-parallel-tabs-banner" in src
    assert "Take over here" in src
    assert "textContent" in src
    assert ".innerHTML" not in src


def test_parallel_tabs_preserved_existing_dashboard_extension_in_env():
    assert WEBUI_ENV.exists(), ".env must exist for this install"
    env = WEBUI_ENV.read_text(encoding="utf-8")
    assert "HERMES_WEBUI_EXTENSION_SCRIPT_URLS" in env
    assert "/extensions/dashboards.js" in env
    assert "/extensions/parallel-tabs.js" in env
