---
name: routines
description: Scheduled AI tasks run by systemd user timers, and the drafts they leave for approval. Use to add, change, pause, run or debug a scheduled task, a recurring job, a timer or a cron-like AI routine, to see why a run failed, or to list, publish or reject drafts waiting for review.
license: MIT
---

# routines

Run `routines --help` first: it is the reference.

| Need | Command |
|---|---|
| Check the installation | `routines doctor --json` |
| Task sheets and their state | `routines list --json` |
| Check a schedule | `routines when "Mon..Fri *-*-* 08:30"` |
| See what `apply` would change in the units | `routines apply --dry-run` |
| Write the timers from the sheets | `routines apply` |
| Run one task now | `routines run <id>` |
| Stop or restart scheduling a task | `routines pause <id>`, `routines resume <id>` |
| Drafts | `routines drafts list --state open --json`, `routines drafts publish <task> <run> <n> --url <url>` |
| Approval inbox | `routines approvals list --json`, `routines approvals decide <task>/<run>/<n> approve` |
| Data written by an earlier version | `routines migrate` (dry run), then `routines migrate --apply` |

A task is a sheet `<tasks folder>/<id>.toml`; after an edit, `apply`. Never write its systemd units by hand.
A task hands over drafts by writing `drafts.json` in `$ROUTINES_RUN`; the fields are in the README.

Reading verbs change nothing. `apply`, `run`, `pause`, `resume`, `migrate --apply` and `drafts publish/reject` do.
`approvals decide` records the owner's decision: run it only when they made it.
