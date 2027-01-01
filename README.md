<div align="center">

# routines

**Scheduled AI tasks on Linux systemd timers, with human-in-the-loop draft approval and headless alert repairs.**

[![Tests](https://github.com/mahdidaemon/routines/actions/workflows/tests.yml/badge.svg)](https://github.com/mahdidaemon/routines/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-3a9bff)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3a9bff)
![Zero Dependencies](https://img.shields.io/badge/dependencies-stdlib%20only-30d158)
![Engine](https://img.shields.io/badge/engine-any%20LLM%20or%20CLI%20agent-7c5cff)

<p>
  <a href="#install">Quick Start</a> ·
  <a href="#use">Usage</a> ·
  <a href="#task-sheet">Task Sheet</a> ·
  <a href="#when-a-run-ends">Safeguards</a>
</p>

<img src="docs/to-review.png" alt="Routines web UI showing a scheduled AI draft waiting for human approval" width="100%">

</div>

---

**Your AI tasks run on a schedule, and nothing goes out until you approve it.**

Each task is a plain TOML sheet, `systemd` user timers handle scheduling and catch-up, and a local web page tracks every run, log, and draft:

- **Engine-agnostic TOML sheets:** choose when it runs, which engine (any CLI agent, OpenAI-compatible API, `browsie`, or shell script), and what to produce.
- **Drafts held for review:** edit, approve, or reject each draft before your publishing script picks it up.
- **Full run history & safeguards:** records status, duration, logs, retries, time limits, and automatic rate-limit deferral.

## Install

Linux with a systemd user session, Python 3.11 or later, no Python packages.

```bash
git clone https://github.com/mahdidaemon/routines && cd routines
./routines install            # writes the config if absent and the unit of the page
./routines install --enable   # also starts the page on http://127.0.0.1:8410 and schedules the active tasks
./routines doctor
```

`./routines uninstall` removes the units it wrote and keeps the config; `--purge` removes the config too.

## Use

A first run with no AI:

```bash
./routines run announcement-draft              # a script writes one draft
./routines drafts list --state open --json     # it waits for review
./routines serve                               # approve it in "To review"
```

```text
$ ./routines run announcement-draft
$ ./routines drafts list \
    --state open --json \
  | jq '.[0] | {task, status, platform, text}'
{
  "task": "announcement-draft",
  "status": "pending",
  "platform": "linkedin",
  "text": "This week's release is out. The changes are listed in the changelog."
}
```

Then the sending side reads `drafts list --state approved` and marks each one with
`drafts publish <task> <run> <n> --url <address>`.

For your own tasks, write sheets, set `active = true` and run `./routines apply`. It writes and removes only the units
it generated, and starts an enabled timer that is inactive. `./routines apply --dry-run` prints the difference first. `./routines --help` lists every verb.

### Task sheet

`<tasks folder>/<id>.toml`, one file per task. Examples in `tasks/`.

| Field | Meaning |
|---|---|
| `name`, `description` | shown in the page |
| `project`, `directory` | folder the task runs in: `owner/name` under the projects folder, or a path |
| `group` | project name used by the draft filter |
| `when` | systemd `OnCalendar` expression |
| `catch_up` | run a missed schedule at the next start (default `true`) |
| `engine` | the name of an engine of your config, `browsie` or `script` |
| `instructions` | what the AI must do |
| `command` | command of a `script` task, as a list |
| `profile`, `sites` | Browsie profile and allowed sites |
| `output` | `resultat` (a text to read) or `brouillons` (drafts to approve) |
| `notify` | Telegram: `echec` (on failure, default), `toujours` (always), `jamais` (never; drafts are still reported) |
| `time_limit`, `retries`, `retry_minutes` | minutes (default 30), new attempts (default 1), minutes between them (default 20) |
| `after`, `after_max` | tasks to wait for, and for how many minutes (default 90) |
| `needed` | command, as a list, asked before each scheduled run: exit code 3 means nothing to do (the reason on stdout), so the task sleeps, with no run in the history, and wakes up by itself when the answer changes. Any other exit code runs it. "Run now" never asks |
| `active`, `waiting` | not scheduled when `active = false`; `waiting` says why and blocks "Run" |
| `env_file` | `KEY=value` file added to the environment of each run |

Run statuses are stored as `ok`, `echec` (failed), `delai` (timed out), `interrompu` (interrupted), `en_cours`
(running) and `limite` (usage limit). Draft statuses are `a_valider` (to review), `valide` (approved), `rejete`
(rejected) and `publie` (published). The page shows them in English.

### When a run ends

- Exit code 0 is `ok`. Nothing checks that the goal was reached: an AI run that exits cleanly counts as a success.
- Past `time_limit` the whole process group is killed.
- A script can pause its own task by writing `{"pause": "reason"}` to `$ROUTINES_RUN/report.json`.
- One run per task at a time. One local model run at a time, with at least 8 GB of memory available.
- A run cut by a reboot is started again when the server starts, if it is less than 48 hours old.
- When an engine says its subscription usage limit is reached, the run is started again after the reset time; a
  fallback engine switches to a local model at once if one is loaded.
- There is no money or token budget: the limits are time and the number of retries.

## What a task can do

- One sheet per task: schedule (systemd `OnCalendar`), engine, instructions, output, notifications.
- The engine is any command line agent or OpenAI compatible endpoint you configure, or a plain script, or a
  Browsie task.
- Each run keeps its status, duration, cost when the engine reports it, result, log and drafts.
- Drafts are edited, approved or rejected one by one. A sending script of yours reads the approved ones.
- A task can be described in one sentence in the page. An engine proposes the sheet, the code checks each field, and
  nothing is created until you confirm.
- A read-only view of the other systemd user timers and the crontab of the machine.

## Configuration

`~/.config/routines/config.toml`. Every top level key is also the variable `ROUTINES_<KEY>` (`HOST` and `PORT` for
`host` and `port`), and a variable set in the environment wins. `ROUTINES_HOME` moves the folder, `ROUTINES_CONFIG`
names one file; a `KEY=value` file (`instance.env`) is read too. Secrets go in `secrets.env` next to the config.
`./routines config` prints what is in force, without secret values.

| Key | Default |
|---|---|
| `tasks`, `data` | `tasks/` of the repository, `~/.local/share/routines` |
| `host`, `port` | `127.0.0.1`, `8410` |
| `projects`, `default_dir` | `~/repos`, this repository |
| `address` | page address used in messages |
| `allowed_hosts`, `frame` | extra accepted `Host` names; origin allowed to frame the page |
| `reading_engine`, `default_engine`, `engine_aliases` | none. See [docs/engines.md](docs/engines.md) |
| `local_url`, `local_default`, `local_skip`, `auto_models`, `local_selector` | llama-swap at `http://127.0.0.1:8080` and which models count |
| `telegram_env` | file with `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` or `TELEGRAM_HOME_CHANNEL` |
| `browsie`, `browsie_url` | folder and address of Browsie |

The engine that reads sentences and the default engine can also be changed in the page, which saves them in
`settings.json` next to the config.

Optional modules, off until their key is set:

| Key | Effect |
|---|---|
| `repair_command` (with `repair_url`, `repair_alive`, `repair_env`, `repair_name`, `repair_prompt`) | a task that fails for good opens a terminal where a coding agent fixes it |
| `gpu_arbiter` | local models wait while something else holds the GPU |
| `hermes_home` | the cron jobs of a Hermes agent in Schedule |
| `accounts_file` | filter drafts by account |
| `review_elsewhere`, `review_url`, `review_name` | tasks (`["content-*"]`) whose drafts are decided in another page, its address and name: they leave "To review" and its counter |
| `like_kinds` | a "like" button on drafts of these kinds |
| `alert_log` | every notification also written as a JSON line |
| `explain_command` | turns a failed run into one sentence |
| `git_push` | sheets created in the page are committed and pushed |
| `timer_names`, `translations`, `links` | JSON files: names of other timers, rewrites of stored texts, links on the Settings page |
| `unit_prefix`, `unit_markers` | name of the generated units, headers of older ones to take over |

### Data from an earlier version

Versions before this one stored French field names. `./routines migrate` shows what would change, `migrate --apply`
backs up and renames data and sheets, `migrate --restore <backup>` puts them back. Stop the timers and the page first. Once the new version has been used,
drafts and pauses have changed and a plain restore refuses: add `--keep-current` to write what they hold now in the
earlier format.
Until the data is migrated, runs are refused.

## Scope

Routines owns the sheets, their timers, the run history and the review of drafts. It publishes nothing: sending is the
job of your own script, which reads only approved drafts. It runs on one machine, for one person, with systemd.

`publish` refuses a draft that was not approved, a published draft can no longer change, and every draft a run deposits
starts as `a_valider` whatever the file says.

"Do not publish, send or delete" is only an instruction in the prompt. The example agent engines skip permission
prompts and a script task can do anything your user can. An agent that ignores the instruction, or follows instructions
found in a page it reads, can act directly or approve its own draft through the local API or the files. The approval
step organises review and is not a sandbox. Give a task only the accounts and keys it needs.

The page has no login. It listens on `127.0.0.1`, checks the `Host` header and requires an `X-Routines` header on
writes. Anyone who can reach the port can create a task and run it, so put authentication in front of any proxy or VPN
name you add to `allowed_hosts`.

## Data sources

| Data | Source |
|---|---|
| Schedules and timers | local systemd: [systemd.timer](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html), [time format](https://www.freedesktop.org/software/systemd/man/latest/systemd.time.html), `systemctl`, `systemd-analyze` |
| Sheets, runs, drafts | local files |
| Notifications | official [Telegram Bot API](https://core.telegram.org/bots/api) |
| Models | the CLIs you configure ([Claude Code](https://code.claude.com/docs/en/cli-reference), [Antigravity](https://antigravity.google/docs/overview/?tab=cli), [pi](https://github.com/earendil-works/pi), [opencode](https://opencode.ai/docs/cli/)) or the [OpenRouter API](https://openrouter.ai/docs/api/api-reference/chat/create-a-chat-completion) and [llama-swap](https://github.com/mostlygeek/llama-swap) |
| Web pages behind a login | [browsie](https://github.com/mahdidaemon/browsie), only for tasks where no API covers the need |

Links checked on 2026-12-24.

## Works with

[content-board](https://github.com/mahdidaemon/content-board) drafts replies and posts; routines holds their approval, or leaves it
to its page (`review_elsewhere`).
[browsie](https://github.com/mahdidaemon/browsie) runs browser tasks. Both are optional, and the skill in
`skills/routines/` lets a coding agent drive routines.

### Drafts hub

Every verb prints JSON on stdout, exits 0 on success, 1 when refused (reason on stderr), 2 on wrong usage.

| Verb | Output |
|---|---|
| `drafts list [--task TASK] [--state approved\|open\|all] --json` | drafts, newest first. `approved`: approved, not published. `open`: waiting for review or approved. `all` is the default |
| `drafts publish TASK RUN ID [--url URL]` | marks an approved draft as published |
| `drafts reject TASK RUN ID` | rejects a draft |
| `drafts liked TASK RUN ID` | records that the like was sent |
| `drafts stopped TASK` | refs of the conversations you stopped |
| `tasks paused --json` | ids of the tasks you paused |

```json
{"task": "weekly-posts", "run": "20300107-070000", "id": "1", "ref": "account/2030-01-07/text",
 "status": "pending", "title": "", "context": "", "text": "", "proposed_text": "",
 "kind": "post", "platform": "", "link": "", "changed_at": null}
```

`status` is `pending`, `approved`, `rejected` or `published`. `text` is what you approved, `proposed_text` what was
deposited.

### Deposit drafts

A run finds its folder in `$ROUTINES_RUN` (also `$DRAFTS_DIR`). It writes there `drafts.json`, a list of
`{"title", "context", "text", "platform", "link", "ref", "kind", "media", "max_chars", "thread"}` where only `text` is
required; media files in `media/`; and a short summary in `result.md`. Any status or id in the file is ignored.

### Approval inbox

`approvals list --json` gives `{"id", "title", "body", "status", "created", "expires"}` items, and
`approvals decide <task>/<run>/<n> approve|reject` decides a pending one.

## Tests

```bash
python3 -m unittest discover -s tests
ruff check . routines
```

They use temporary folders, a fake `systemctl` and `systemd-run`, and fake CLIs: no real timer or model is used. They
need Linux with `systemd-analyze`.

## Limits

- Linux with systemd only. Timers survive the server and there is no scheduler process to keep alive.
- Real agent CLIs and their output formats can change; the tests use recorded shapes.
- Files instead of a database: each run is a folder of JSON, Markdown and a log.
- Standard library only, and a page in plain JavaScript with one vendored file (`marked`, MIT).

## License

MIT

## Model chains

Declare `[chains.<key>]` and `[chain_models."<id>"]` in `config.toml` to order models (and their reasoning level) per kind of work on the Settings page. The choice is saved in `settings.json` for your own engines and scripts to read; see `routines_core/chains.py`.
