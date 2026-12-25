from ..domain.retrospective import RETROSPECTIVE_TEMPLATE

LIST_FINISHED_HINT = (
    "Every Task in this List is now done or deferred. "
    "Write the Retrospective and call complete_list to close it."
)

WORKFLOW_TEXT = f"""\
You can track your work in ToDo Manager. Use it for work that has several steps or that the Human \
will want to review later.

Workflow:
1. Before starting multi-step work, call list_projects, then create_list with a Brief (the goal and \
context) and the planned Tasks. Lists created without a Project go to the Inbox.
2. Call start_task when you begin a Task. If a reply contains a notice that someone else is working \
on it, check with the Human before continuing.
3. Call complete_task when a Task is finished; add a short Retrospective when you learned something. \
If a Task is waiting, keep it open and record who or what it waits on, what is needed, and when to \
check again.
4. If a Task will not be done in this List, call defer_task with a reason. Do not leave stale Tasks open.
5. When every Task is done or deferred, call complete_list. A Retrospective is required. Use this \
structure:

{RETROSPECTIVE_TEMPLATE}
6. If the whole List is no longer wanted, call abandon_list with a reason.

Completing the last Task does not close the List; you must call complete_list yourself. \
Follow-ups in a Retrospective are text only; create new Lists for them if they need tracking.
"""

AGENTS_MD_TEXT = """\
## ToDo Manager

- Before starting multi-step work, call `list_projects` and publish the goal and verifiable tasks \
with `create_list` in the matching project (Inbox if none fits). When resuming the same work, update \
its existing list. Use `add_tasks` when the scope expands.
- Call `start_task` when starting each task. If another owner is active, coordinate with the user. \
After verification, call `complete_task` and record the result. If a Task is waiting, keep it open \
and record who or what it waits on, what is needed, and when to check again. Use `defer_task` with \
a reason when work moves out of scope.
- When every task is complete or deferred, call `complete_list` with Outcome, Deviations, Lessons \
and Follow-ups. Write each Follow-up as `Decision:`, `Tracked as #N:`, or `Note:`. Report the list \
ID and what was actually verified.
"""
