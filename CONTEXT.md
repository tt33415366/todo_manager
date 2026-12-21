# ToDo Manager

A personal work tracker shared by one human owner and their agents, used to plan work as Lists of Tasks and to look back on finished work through retrospectives.

## Structure

**Project**:
A long-lived grouping of related Lists. Has no Deadline or Retrospective of its own.
_Avoid_: Workspace, folder, category

**Archived**:
A Project hidden from the overview because its work has ended; its Done Lists still appear in history.

**Inbox**:
The built-in default Project that holds Lists created without choosing a Project.

**List**:
A unit of work with a goal, belonging to exactly one Project and optionally broken into Tasks; a List with no Tasks is itself a single to-do item.
_Avoid_: ToDo List, checklist, plan

**Task**:
One step within a List. Tasks have no sub-tasks.
_Avoid_: Item, subtask, step, todo

## Status

**Open**:
A List or Task that is not finished. For a Task, also means not yet started.

**In progress**:
A Task that some Actor is currently working on. Lists have no In progress status.

**Done**:
A List or Task that has been completed. A List can only be Done when every Task in it is Done or Deferred.

**Deferred**:
A Task deliberately not done in this List, with a stated reason; it does not block the List from being Done and may be reopened or moved to another List later.
_Avoid_: Cancelled, postponed, skipped

**Abandoned**:
A List given up as a whole, with a stated reason.
_Avoid_: Cancelled, dropped

**Move**:
Relocating a Task to another Open List, or a List to another Project; the item keeps its identity and history, and a Deferred Task becomes Open.

**Reopen**:
Returning a Done, Deferred, or Abandoned item to Open; its Retrospective is kept.

**Progress**:
For a List with Tasks, the count of Done Tasks over all Tasks that are not Deferred.

## Actors and history

**Actor**:
Whoever performs a change — either the Human or a named Agent.

**Human**:
The single owner of the system, acting through the web UI.
_Avoid_: User, admin

**Agent**:
An AI program acting on Lists and Tasks through the MCP service, possibly from a remote device, identified by the name bound to its Agent Token.
_Avoid_: Bot, client

**Agent Token**:
A secret issued by the Human to one named Agent; it is that Agent's identity and can be revoked.

**Owner Token**:
The secret the Human uses to sign in to the web UI, generated on first start.

**Local request**:
A web UI request that connects directly from the machine the server runs on, not relayed by a proxy. When enabled in Settings, it is treated as the Human without an Owner Token.

**Activity**:
An append-only record of one change: what changed, which Actor made it, and when.
_Avoid_: Event, audit entry

**Settings**:
The server parameters the Human can adjust from the web UI, each taking its value from a command-line flag, an environment variable, the config file, or a default. Some changes only apply after a restart.
_Avoid_: Config (for the values themselves; "config page" and "config file" remain as names of the UI page and the file)

## Content and time

**Brief**:
A short statement written before work starts on a List or Task: its goal and context.
_Avoid_: Introduction, description, summary

**Retrospective**:
A written look-back on a finished List or Task: what happened, what was learned. Required from an Agent marking a List Done; encouraged but optional for Tasks and for the Human.
_Avoid_: Review, summary, postmortem

**Deadline**:
An optional due date (day precision) on a List or Task.
_Avoid_: Due time, ETA

**Overdue**:
A List or Task whose Deadline has passed while it is not yet Done.

**Schedule**:
The Human's planning view, made of the Backlog and a Calendar over the same date range. Only Lists are scheduled, never Tasks.

**Planned day**:
The single day on which the Human intends to work on a List, set by placing it on the Calendar; a List has at most one. Independent of the Deadline, which it never changes. Kept when the List stops being Open, so a Reopen restores it; while the List is Done it no longer places it on the Calendar (see Finished day).
_Avoid_: Scheduled date, due day

**Finished day**:
The local day on which a List became Done. On the Calendar a Done List sits on its Finished day, whether or not it had a Planned day. Only Done Lists have one; Abandoned Lists do not appear on the Calendar.
_Avoid_: Done date, completion date

**Closed day**:
The local day on which a List became Done or Abandoned. History groups and filters Lists by it. For a Done List it is the same day as its Finished day.
_Avoid_: End date

**Stint**:
One continuous period during which a Task was In progress, from its start by one Actor until it became Done or Deferred, another Actor took it over, or its List was closed for the last time. A Task can have several Stints, and has none if it was never started.
_Avoid_: Bar, segment, duration

**Work span**:
The period from the start of a List's earliest Stint to the moment the List was closed. A List with no Stints has no Work span. Stints follow their Task on a Move, so a Work span can begin before the List was created.
_Avoid_: Duration, lifetime

**Day list**:
The History view that groups closed Lists under their Closed day.
_Avoid_: Timeline

**Gantt**:
The History view that draws the same closed Lists on a shared time axis, each with its Work span and the Stints of its Tasks.
_Avoid_: Timeline, chart

**Missed**:
An Open List whose Planned day has passed. It stays on that day and also returns to the Backlog as unplanned; nothing moves it automatically.
_Avoid_: Slipped, late (Overdue concerns the Deadline)

**Backlog**:
The Open Lists available to place on the Calendar, ordered by Deadline; Lists without a Deadline come last, and Overdue Lists are always included.
_Avoid_: Queue, inbox (Inbox is a Project)
