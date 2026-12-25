from todo_manager.server.workflow import AGENTS_MD_TEXT, LIST_FINISHED_HINT, RETROSPECTIVE_TEMPLATE, WORKFLOW_TEXT


def test_template_has_the_four_sections():
    for heading in ("## Outcome", "## Deviations", "## Lessons", "## Follow-ups"):
        assert heading in RETROSPECTIVE_TEMPLATE


def test_workflow_text_mentions_the_key_tools_and_the_template():
    for name in ("create_list", "start_task", "defer_task", "complete_task", "complete_list"):
        assert name in WORKFLOW_TEXT
    assert RETROSPECTIVE_TEMPLATE.strip() in WORKFLOW_TEXT


def test_agents_md_text_mentions_the_tools_it_relies_on():
    for name in ("list_projects", "create_list", "add_tasks", "start_task", "complete_task", "defer_task", "complete_list"):
        assert f"`{name}`" in AGENTS_MD_TEXT


def test_finished_hint_points_at_complete_list():
    assert "complete_list" in LIST_FINISHED_HINT


def test_follow_ups_are_split_into_decision_tracked_and_note():
    for text in (RETROSPECTIVE_TEMPLATE, WORKFLOW_TEXT, AGENTS_MD_TEXT):
        assert "Decision:" in text
        assert "Tracked as #" in text
        assert "Note:" in text


def test_waiting_tasks_record_who_what_and_when():
    for text in (WORKFLOW_TEXT, AGENTS_MD_TEXT):
        assert "who or what it waits on" in text
        assert "when to check again" in text
