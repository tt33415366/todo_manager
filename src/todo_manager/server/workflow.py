RETROSPECTIVE_TEMPLATE = """\
## Outcome
What was completed.

## Deviations
What changed compared with the Brief, and why.

## Lessons
What to reuse or avoid next time.

## Follow-ups
Open items left behind (text only; create new Lists yourself if they need tracking).
"""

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
3. Call complete_task when a Task is finished; add a short Retrospective when you learned something.
4. If a Task will not be done in this List, call defer_task with a reason. Do not leave stale Tasks open.
5. When every Task is done or deferred, call complete_list. A Retrospective is required. Use this \
structure:

{RETROSPECTIVE_TEMPLATE}
6. If the whole List is no longer wanted, call abandon_list with a reason.

Completing the last Task does not close the List; you must call complete_list yourself. \
Follow-ups in a Retrospective are text only; create new Lists for them if they need tracking.
"""
