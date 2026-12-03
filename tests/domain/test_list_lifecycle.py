import pytest

from todo_manager.domain.activity import for_list
from todo_manager.domain.errors import RuleViolation
from todo_manager.domain.lists import TaskDraft, abandon_list, complete_list, create_list, reopen_list, update_list
from todo_manager.domain.tasks import complete_task, defer_task


def test_complete_list_rejects_unfinished_tasks(session, agent):
    lst = create_list(session, agent, "L", tasks=[TaskDraft("a"), TaskDraft("b")])
    complete_task(session, agent, lst.tasks[0].id)

    with pytest.raises(RuleViolation) as error:
        complete_list(session, agent, lst.id, "retro")

    assert error.value.details == {"remaining_tasks": [{"id": lst.tasks[1].id, "title": "b", "status": "open"}]}


def test_completing_the_last_task_leaves_the_list_open(session, agent):
    lst = create_list(session, agent, "L", tasks=[TaskDraft("a")])

    complete_task(session, agent, lst.tasks[0].id)

    assert lst.status == "open"


def test_rejected_complete_list_leaves_the_list_open(session, agent):
    lst = create_list(session, agent, "L", tasks=[TaskDraft("a")])

    with pytest.raises(RuleViolation):
        complete_list(session, agent, lst.id, "retro")

    assert lst.status == "open"


def test_update_list_retrospective_after_reopen(session, agent):
    lst = create_list(session, agent, "L")
    complete_list(session, agent, lst.id, "old")
    reopen_list(session, agent, lst.id)

    update_list(session, agent, lst.id, retrospective="new")

    assert lst.retrospective == "new"


def test_agent_needs_a_retrospective_but_the_human_does_not(session, human, agent):
    lst = create_list(session, agent, "L")

    with pytest.raises(RuleViolation):
        complete_list(session, agent, lst.id, "   ")
    complete_list(session, human, lst.id)

    assert (lst.status, lst.closed_by) == ("done", "human")
    assert lst.closed_at is not None


def test_deferred_tasks_do_not_block_completion(session, agent):
    lst = create_list(session, agent, "L", tasks=[TaskDraft("a"), TaskDraft("b")])
    complete_task(session, agent, lst.tasks[0].id)
    defer_task(session, agent, lst.tasks[1].id, "later")

    complete_list(session, agent, lst.id, "## Outcome\nShipped")

    assert (lst.status, lst.retrospective) == ("done", "## Outcome\nShipped")


def test_abandon_and_reopen_keep_the_retrospective(session, agent):
    lst = create_list(session, agent, "L")

    with pytest.raises(RuleViolation):
        abandon_list(session, agent, lst.id, "")
    abandon_list(session, agent, lst.id, "no longer needed")
    assert (lst.status, lst.abandon_reason) == ("abandoned", "no longer needed")
    with pytest.raises(RuleViolation):
        complete_list(session, agent, lst.id, "retro")

    reopen_list(session, agent, lst.id)
    assert (lst.status, lst.abandon_reason, lst.closed_at) == ("open", "", None)

    complete_list(session, agent, lst.id, "retro")
    reopen_list(session, agent, lst.id)
    assert lst.retrospective == "retro"
    with pytest.raises(RuleViolation):
        reopen_list(session, agent, lst.id)

    assert [a.action for a in for_list(session, lst.id)] == [
        "list.created",
        "list.abandoned",
        "list.reopened",
        "list.completed",
        "list.reopened",
    ]
