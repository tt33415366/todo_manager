# Planned day is separate from Deadline

Placing a List on the Schedule Calendar sets a Planned day, a new optional field on the List, and never edits the Deadline. We chose this over reusing the Deadline as the calendar date because the Deadline is a commitment while the Planned day is an intention: overwriting it would make an Overdue List look rescheduled and would reorder the Backlog, which is sorted by Deadline, while the Human is planning.

## Consequences

- A List can be Overdue (Deadline passed) and Missed (Planned day passed) independently; the two are different signals.
- Planning a List after its Deadline, or on a past day, is allowed and only flagged in the UI.
- Planned day changes are recorded as Activity, like every other change.
- Planned day is kept when a List stops being Open, so a Reopen restores it.
