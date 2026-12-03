from todo_manager.server.workflow import LIST_FINISHED_HINT, RETROSPECTIVE_TEMPLATE, WORKFLOW_TEXT


def test_template_has_the_four_sections():
    for heading in ("## Outcome", "## Deviations", "## Lessons", "## Follow-ups"):
        assert heading in RETROSPECTIVE_TEMPLATE


def test_workflow_text_mentions_the_key_tools_and_the_template():
    for name in ("create_list", "start_task", "defer_task", "complete_task", "complete_list"):
        assert name in WORKFLOW_TEXT
    assert RETROSPECTIVE_TEMPLATE.strip() in WORKFLOW_TEXT


def test_finished_hint_points_at_complete_list():
    assert "complete_list" in LIST_FINISHED_HINT
