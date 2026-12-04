from sqlalchemy.orm import Session

from todo_manager.domain.models import List

EXPECTED_LIST_TOOLS = {
    "list_projects", "create_project", "list_lists", "get_list", "create_list",
    "update_list", "complete_list", "abandon_list", "reopen_list",
}


def test_list_tools_are_registered(claude):
    assert EXPECTED_LIST_TOOLS <= claude.tool_names()


def test_create_list_is_attributed_to_the_token_agent_and_defaults_to_inbox(claude, codex):
    created = claude.call(
        "create_list", title="Ship v1", brief="Release it",
        tasks=[{"title": "a"}, {"title": "b", "deadline": "2027-01-31"}],
    )

    assert not created.is_error
    assert created.data["project"]["name"] == "Inbox"
    assert created.data["created_by"] == "agent:claude"
    fetched = codex.call("get_list", list_id=created.data["id"]).data
    assert [t["title"] for t in fetched["tasks"]] == ["a", "b"]
    assert fetched["tasks"][1]["deadline"] == "2027-01-31"
    assert fetched["progress"] == {"done": 0, "counted": 2, "deferred": 0}


def test_a_failed_call_persists_nothing(claude):
    failed = claude.call("create_list", title="L", tasks=[{"title": " "}])

    assert failed.is_error
    assert claude.call("list_lists", status="all").data["lists"] == []


def test_projects_can_be_created_and_listed(claude):
    work = claude.call("create_project", name="Work").data

    names = [p["name"] for p in claude.call("list_projects").data["projects"]]

    assert names == ["Inbox", "Work"]
    assert claude.call("create_project", name="Work").is_error
    assert work["is_inbox"] is False


def test_list_lists_filters_by_project_and_status(claude):
    work = claude.call("create_project", name="Work").data["id"]
    in_work = claude.call("create_list", title="A", project_id=work).data["id"]
    finished = claude.call("create_list", title="B").data["id"]
    claude.call("complete_list", list_id=finished, retrospective="done")

    def ids(**arguments):
        return [lst["id"] for lst in claude.call("list_lists", **arguments).data["lists"]]

    assert ids() == [in_work]
    assert ids(project_id=work) == [in_work]
    assert ids(status="done") == [finished]
    assert sorted(ids(status="all")) == sorted([in_work, finished])
    assert claude.call("list_lists", status="bogus").is_error


def test_complete_list_rejects_unfinished_tasks_and_a_blank_retrospective(claude):
    with_task = claude.call("create_list", title="L", tasks=[{"title": "a"}]).data["id"]
    unfinished = claude.call("complete_list", list_id=with_task, retrospective="x")
    assert unfinished.is_error and "remaining_tasks" in unfinished.text

    empty = claude.call("create_list", title="Solo").data["id"]
    assert claude.call("complete_list", list_id=empty, retrospective="  ").is_error

    done = claude.call("complete_list", list_id=empty, retrospective="## Outcome\nok")
    assert (done.data["status"], done.data["retrospective"]) == ("done", "## Outcome\nok")
    assert done.data["closed_by"] == "agent:claude"


def test_abandon_and_reopen(claude):
    list_id = claude.call("create_list", title="L").data["id"]

    assert claude.call("abandon_list", list_id=list_id, reason="").is_error
    abandoned = claude.call("abandon_list", list_id=list_id, reason="not needed")
    assert (abandoned.data["status"], abandoned.data["abandon_reason"]) == ("abandoned", "not needed")

    reopened = claude.call("reopen_list", list_id=list_id)
    assert (reopened.data["status"], reopened.data["abandon_reason"]) == ("open", "")


def test_update_list_sets_clears_and_moves(claude):
    work = claude.call("create_project", name="Work").data["id"]
    list_id = claude.call("create_list", title="Old").data["id"]

    updated = claude.call("update_list", list_id=list_id, title="New", deadline="2027-02-01", project_id=work)
    assert (updated.data["title"], updated.data["deadline"], updated.data["project"]["name"]) == (
        "New", "2027-02-01", "Work",
    )

    cleared = claude.call("update_list", list_id=list_id, clear_deadline=True)
    assert cleared.data["deadline"] is None
    assert claude.call("update_list", list_id=list_id, deadline="soon").is_error
    assert claude.call("get_list", list_id=9999).is_error


def test_a_failed_commit_is_an_error_and_persists_nothing(claude, monkeypatch):
    real_commit = Session.commit

    def fail_for_lists(self):  # the auth middleware commits too; only break the tool's write
        if any(isinstance(obj, List) for obj in self.identity_map.values()):
            raise RuntimeError("disk full")
        return real_commit(self)

    with monkeypatch.context() as patch:
        patch.setattr(Session, "commit", fail_for_lists)
        failed = claude.call("create_list", title="L")

    assert failed.is_error
    assert claude.call("list_lists", status="all").data["lists"] == []