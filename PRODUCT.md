# Product: routines

## Surface & Mode
- Platform: web page (desktop 1440, mobile 390 / touch 448, iframe embedded in the hub)
- Mode: Operate (daily cockpit: review drafts, see what runs, failed or comes next, manage the schedule)

## Users & Job
- Primary user: one person running scheduled AI tasks on a Linux machine with systemd user timers.
- Core job: approve or reject the texts a task prepared, see what is running or failed, and know what comes next.
- Day-1 experience: no tasks and no runs: Today stays calm and offers one next step (New task); nothing looks broken at zero.

## Mental Model (<= 4 objects)
1. Drafts to review: texts waiting for approval, with their conversation, media and edit box.
2. Schedule: task sheets (TOML) and what else is scheduled on the machine (PC timers, Browsie, Hermes, crontab).
3. Runs: what is running, what failed, and every past run with result and log (Today, History, task, run pages).
4. Settings: reading and default engines, notifications, local models, links to the other tools.

## Real Volume & Constraints (measured 2026-12-28 on the live instance)
- 48 tasks, 326 runs (33 failures in the last 7 days, 1 running), 422 drafts (all rejected or published at that moment),
  12 PC timers, 1 crontab entry, 2 Hermes jobs, 0 Browsie schedules; 12 drafts / 38 runs on the synthetic demo instance.
- Preserved capabilities: every view, action, endpoint and keyboard path of the previous page stays reachable; stdlib
  server, no build step, CSP, English UI, CLI untouched.
- Cut or folded from primary view: zero counters drop to one quiet line, paused or inactive tasks fold, quiet PC timers
  and system timers fold, latest runs fold, approval help folds, History shows 50 rows then 50 more, rare draft actions
  move to a More menu, long context and descriptions fold.

## Surfaces
- Standalone page and iframe in the hub (`in-hub`: no brand or theme row, hub owns the theme).
- Touch: 44 px targets, bottom tab bar with all six views, 16 px fields; keyboard: Tab order, Escape closes menus and
  dialogs, focus returned to the opener.
