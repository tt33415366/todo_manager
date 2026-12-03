from datetime import date

from todo_manager.domain.lists import TaskDraft, create_list
from todo_manager.domain.tasks import complete_task
from todo_manager.server.serialize import list_dict, project_dict, task_dict


def test_list_dict_with_tasks_and_progress(session, agent):
    lst = create_list(
        session, agent, "Ship", brief="b", deadline=date(2027, 1, 31),
        tasks=[TaskDraft("a"), TaskDraft("b", deadline=date(2027, 1, 15))],
    )
    complete_task(session, agent, lst.tasks[0].id)

    data = list_dict(lst, include_tasks=True)

    assert data["project"] == {"id": lst.project_id, "name": "Inbox"}
    assert (data["status"], data["deadline"], data["created_by"]) == ("open", "2027-01-31", "agent:claude")
    assert data["progress"] == {"done": 1, "counted": 2, "deferred": 0}
    assert data["task_count"] == 2
    assert [t["title"] for t in data["tasks"]] == ["a", "b"]
    assert data["tasks"][1]["deadline"] == "2027-01-15"
    assert data["tasks"][0]["status"] == "done"
    assert data["tasks"][0]["completed_by"] == "agent:claude"
    assert "tasks" not in list_dict(lst)
    assert data["created_at"].endswith("+00:00")
    assert data["tasks"][0]["created_at"].endswith("+00:00")


def test_list_without_tasks_has_no_progress(session, agent):
    data = list_dict(create_list(session, agent, "Solo"))

    assert data["progress"] is None
    assert data["task_count"] == 0


def test_project_and_task_dicts(session, agent):
    lst = create_list(session, agent, "L", tasks=[TaskDraft("a")])

    assert project_dict(lst.project) == {
        "id": lst.project_id, "name": "Inbox", "is_inbox": True, "archived": False,
    }
    task = task_dict(lst.tasks[0])
    assert (task["list_id"], task["position"], task["status"], task["assignee"]) == (lst.id, 0, "open", None)
