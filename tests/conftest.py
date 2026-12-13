"""The suite is often run by an agent: its session must not look like the tested one's."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _not_inside_an_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "CLAUDE_CODE_SESSION_ID",
        "CODEX_THREAD_ID",
        "CURSOR_CONVERSATION_ID",
        "ANTIGRAVITY_CONVERSATION_ID",
    ):
        monkeypatch.delenv(name, raising=False)
