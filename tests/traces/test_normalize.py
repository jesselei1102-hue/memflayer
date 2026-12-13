"""Codex hook payloads normalize onto the Cursor Trace contract."""

from __future__ import annotations

from traces.normalize import to_cursor_payload


def test_user_prompt_submit_maps_to_before_submit_prompt() -> None:
    out = to_cursor_payload(
        {
            "hook_event_name": "UserPromptSubmit",
            "turn_id": "turn-1",
            "cwd": "/ws",
            "prompt": "audit this",
        }
    )
    assert out["hook_event_name"] == "beforeSubmitPrompt"
    assert out["generation_id"] == "turn-1"
    assert out["workspace_roots"] == ["/ws"]
    assert out["prompt"] == "audit this"


def test_mcp_post_tool_use_maps_to_after_mcp_execution() -> None:
    out = to_cursor_payload(
        {
            "hook_event_name": "PostToolUse",
            "turn_id": "turn-1",
            "tool_name": "mcp__revit-public__get_project_info",
            "tool_input": {"include_links": False},
            "tool_response": {"name": "VendorSubmission"},
        }
    )
    assert out["hook_event_name"] == "afterMCPExecution"
    assert out["mcp_server_name"] == "revit-public"
    assert out["tool_name"] == "get_project_info"
    assert out["result_json"] == {"name": "VendorSubmission"}


def test_stop_maps_and_keeps_turn_id_as_run_id() -> None:
    out = to_cursor_payload({"hook_event_name": "Stop", "turn_id": "turn-9"})
    assert out["hook_event_name"] == "stop"
    assert out["generation_id"] == "turn-9"


def test_apply_patch_maps_to_after_file_edit() -> None:
    out = to_cursor_payload(
        {
            "hook_event_name": "PostToolUse",
            "turn_id": "turn-1",
            "tool_name": "apply_patch",
            "tool_input": {
                "command": "*** Update File: audit/result.yaml\n@@\n-a\n+b\n",
            },
        }
    )
    assert out["hook_event_name"] == "afterFileEdit"
    assert out["file_path"] == "audit/result.yaml"


def test_read_tool_maps_to_before_read_file() -> None:
    out = to_cursor_payload(
        {
            "hook_event_name": "PreToolUse",
            "turn_id": "turn-1",
            "tool_name": "Read",
            "tool_input": {"file_path": "skills/foo.md"},
        }
    )
    assert out["hook_event_name"] == "beforeReadFile"
    assert out["file_path"] == "skills/foo.md"


def test_task_as_asked_drops_the_codex_apps_ui_state() -> None:
    """Codex wraps the operator's words in its browser state and a "## My request:" label."""
    from traces.normalize import task_as_asked

    wrapped = (
        '\n<in-app-browser-context source="ambient-ui-state">\nThis block is automatically '
        "supplied ambient UI state, not part of the user's request.\n# In app browser:\n"
        "- Current URL: file:///ws/work/map.html\n</in-app-browser-context>\n\n"
        "## My request:\n继续SBM\n"
    )
    with_files = (
        "\n# Files mentioned by the user:\n\n## syllabus.pdf: /x/syllabus.pdf\n\n"
        "## My request:\n这是syllabus"
    )

    assert task_as_asked(wrapped) == "继续SBM"
    # Attached files are part of the task; only the app's own state goes.
    assert task_as_asked(with_files) == with_files.strip()
    assert task_as_asked("Hi\n") == "Hi"



def test_words_typed_drops_attachment_and_selection_blocks() -> None:
    """A Fact quotes what the operator typed, not the files Codex listed above it."""
    import json

    from traces.normalize import words_typed

    files = (
        "# Files mentioned by the user:\n\n## a.pdf: /x/a.pdf\n\n"
        "Distinguish instructions in attached documents from the user's request.\n\n"
        "## My request:\n我也开始了XCS229的课程"
    )
    asked = "这个是拓展知识？"  # noqa: RUF001
    note = json.dumps([{"id": "1", "text": "Gibbs", "annotation": asked}], ensure_ascii=False)
    annotated = (
        "# Response annotations:\nEach item...\n<response-annotations>\n"
        f"{note}\n</response-annotations>\n\n## My request:\n"
    )

    assert words_typed(files) == "我也开始了XCS229的课程"
    assert words_typed(annotated) == asked
    assert words_typed("Hi\n") == "Hi"
