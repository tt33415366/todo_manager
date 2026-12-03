EXPECTED_TASK_TOOLS = {
    "add_tasks", "update_task", "start_task", "complete_task",
    "defer_task", "reopen_task", "move_task", "delete_task",
}


def make_list(client, *titles, **kwargs):
    return client.call("create_list", title="L", tasks=[{"title": t} for t in titles], **kwargs).data


def test_all_seventeen_tools_are_registered(claude):
    assert len(claude.tool_names()) == 17
    assert EXPECTED_TASK_TOOLS <= claude.tool_names()


def test_start_then_complete_the_last_task_hints_at_closing_the_list(claude):
    lst = make_list(claude, "a", "b")
    a, b = (t["id"] for t in lst["tasks"])

    started = claude.call("start_task", task_id=a).data
    assert (started["status"], started["assignee"]) == ("in_progress", "agent:claude")

    first = claude.call("complete_task", task_id=a, retrospective="smooth").data
    assert (first["status"], first["retrospective"]) == ("done", "smooth")
    assert "next_step" not in first

    last = claude.call("complete_task", task_id=b).data
    assert "complete_list" in last["next_step"]
    assert claude.call("get_list", list_id=lst["id"]).data["status"] == "open"


def test_deferring_the_last_unfinished_task_also_hints(claude):
    lst = make_list(claude, "a", "b")
    a, b = (t["id"] for t in lst["tasks"])
    claude.call("complete_task", task_id=a)

    assert claude.call("defer_task", task_id=b, reason=" ").is_error
    deferred = claude.call("defer_task", task_id=b, reason="out of scope").data

    assert (deferred["status"], deferred["defer_reason"]) == ("deferred", "out of scope")
    assert "complete_list" in deferred["next_step"]


def test_another_agent_gets_a_notice_for_a_task_in_progress(claude, codex):
    task_id = make_list(claude, "a")["tasks"][0]["id"]
    claude.call("start_task", task_id=task_id)

    result = codex.call("complete_task", task_id=task_id)

    assert not result.is_error
    assert "agent:claude" in result.data["notice"]
    assert result.data["completed_by"] == "agent:codex"
    assert "notice" not in claude.call("reopen_task", task_id=task_id).data


def test_add_tasks_inserts_at_a_position_and_move_task_changes_lists(claude):
    source = make_list(claude, "a", "b")
    target = make_list(claude, "t")

    added = claude.call("add_tasks", list_id=source["id"], tasks=[{"title": "x"}], position=1)
    assert [t["position"] for t in added.data["tasks"]] == [1]
    titles = [t["title"] for t in claude.call("get_list", list_id=source["id"]).data["tasks"]]
    assert titles == ["a", "x", "b"]

    moved = claude.call("move_task", task_id=added.data["tasks"][0]["id"], target_list_id=target["id"], position=0)
    assert (moved.data["list_id"], moved.data["position"]) == (target["id"], 0)
    assert claude.call("move_task", task_id=moved.data["id"], target_list_id=target["id"]).is_error


def test_update_task_and_reopen_keep_the_retrospective(claude):
    task_id = make_list(claude, "a")["tasks"][0]["id"]
    claude.call("complete_task", task_id=task_id, retrospective="first")

    reopened = claude.call("reopen_task", task_id=task_id).data
    assert (reopened["status"], reopened["retrospective"]) == ("open", "first")

    updated = claude.call(
        "update_task", task_id=task_id, title="A!", retrospective="second", deadline="2027-03-01"
    ).data
    assert (updated["title"], updated["retrospective"], updated["deadline"]) == ("A!", "second", "2027-03-01")
    assert claude.call("update_task", task_id=task_id, clear_deadline=True).data["deadline"] is None


def test_agents_delete_only_their_own_open_tasks(claude, codex):
    lst = make_list(claude, "mine")
    mine = lst["tasks"][0]["id"]
    [theirs] = codex.call("add_tasks", list_id=lst["id"], tasks=[{"title": "theirs"}]).data["tasks"]

    assert claude.call("delete_task", task_id=theirs["id"]).is_error
    assert claude.call("delete_task", task_id=mine).data == {"deleted": mine}
    remaining = [t["title"] for t in claude.call("get_list", list_id=lst["id"]).data["tasks"]]
    assert remaining == ["theirs"]
    assert claude.call("start_task", task_id=9999).is_error
