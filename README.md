# Routines

Scheduled AI tasks for one person on one Linux machine: each task is a TOML sheet, systemd user timers run it, and a
local web page shows the runs and holds the drafts that wait for your approval.

![A draft waiting for approval in the To review view](docs/to-review.png)

The picture is a render of the page after running `tasks/announcement-draft.toml`, which needs no AI.

## Features

- One sheet per task in `tasks/`: schedule (systemd `OnCalendar`), engine, instructions, output, notifications.
- Engines: Claude Code CLI, Antigravity CLI, a local model behind llama-swap (through `pi`), OpenRouter (through
  `opencode`), a plain script, or a browser-agents task.
- Each run keeps its status, duration, cost when the engine reports it, result, log and drafts.
- Drafts are edited, approved or rejected one by one. A sending script of yours reads the approved ones.
- A task can be described in one sentence in the page. An engine proposes the sheet, the code checks each field, and
  nothing is created until you confirm.
- A task can wait for other tasks of the day before it starts (`apres`).
- Optional Telegram messages for failures and drafts.
- A read-only view of the other systemd user timers and the crontab of the machine.

## Requirements

- Linux with a systemd user session (`systemctl --user`, `systemd-run`, `systemd-analyze`).
- Python 3.11 or later. No Python packages.
- Per engine, only if you use it: `claude`, `agy`, `pi` with llama-swap, `opencode`, or
  browser-agents (a separate browser task runner, expected in the projects folder).

## Install and use

```bash
git clone <this repository> ~/routines && cd ~/routines
python3 -I routines.py lancer announcement-draft     # one run of the script example
python3 -I routines.py attente announcement-draft    # its draft, waiting for review
python3 -I serveur.py                                # the page on http://127.0.0.1:8410
```

Approve the draft in "To review", then the sending side reads it and marks it:

```bash
python3 -I routines.py valides announcement-draft           # approved drafts, as JSON
python3 -I routines.py publie announcement-draft <run> 1    # <run> is the "passage" field of that JSON
```

Schedule your tasks: set `actif = true` in a sheet, then `python3 -I routines.py appliquer`. It writes and removes only
the `routine-<id>` units it generated. `python3 -I routines.py --help` lists the other commands.

To keep the page running, `systemd/routines.service` is provided (it expects the repository in `~/routines`):

```bash
cp systemd/routines.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now routines
```

The commands of the first two blocks were run in a sandbox with `systemctl` faked. Installing the service and real
timers, and the AI engines, were not exercised while preparing this repository.

## Your instance

Keep your task sheets and settings in a folder of your own (a private repository, for instance) and point the engine to
it with `~/.config/routines/instance.env`, `KEY=value` lines read by the server, the timers and the command line:

```
ROUTINES_TACHES=~/my-routines/tasks
ROUTINES_DEFAULT_DIR=~/my-routines
ROUTINES_ADRESSE=https://routines.example.net
ROUTINES_ALLOWED_HOSTS=routines.example.net
```

A variable set in the environment wins over the file. `ROUTINES_CONFIG` names another file.

## Optional modules

All are off until their setting is there.

| Setting | What it does |
|---|---|
| `ROUTINES_REPAIR_COMMAND` (and `_URL`, `_ALIVE`, `_ENV`, `_NAME`, `_PROMPT`) | a task that fails for good opens a terminal where a coding agent fixes it, see `repair.py` |
| `ROUTINES_GPU_ARBITER` | local models wait while something else holds the GPU, see `gpu.py` |
| `ROUTINES_HERMES_HOME` | the cron jobs of a Hermes agent in Schedule, with pause and resume |
| `ROUTINES_ACCOUNTS_FILE` | filter drafts by account, see `accounts.py` |
| `ROUTINES_LIKE_KINDS` | "like" button on drafts whose `ref` is `account|kind|...`; your sending script sends it, then `routines.py aime` |
| `ROUTINES_ALERT_LOG` | every notification also written as a JSON line |
| `ROUTINES_EXPLAIN_COMMAND` | a command that turns a failed run into one sentence |
| `ROUTINES_GIT_PUSH=1` | sheets created in the page are committed and pushed |
| `ROUTINES_TIMER_NAMES`, `ROUTINES_TRANSLATIONS`, `ROUTINES_LINKS` | JSON files: names of other timers, rewrites of stored texts, links on the Settings page |
| `ROUTINES_UNIT_PREFIX`, `ROUTINES_UNIT_MARKERS` | name of the generated units, and headers of older ones to take over |
| `ROUTINES_ENGINE_ALIASES` | other names of engines, `old=new` |
| `ROUTINES_LOCAL_URL`, `_LOCAL_DEFAULT`, `_LOCAL_SKIP`, `_AUTO_MODELS`, `_LOCAL_SELECTOR` | llama-swap address and which models count |
| `ROUTINES_OPENROUTER_KEY_GLOB` | one OpenRouter key per project |

## Controls and limits of a task

### When a run ends

- The engine process or the script exits. Exit code 0 is `ok`. There is no check that the goal was reached: an AI run
  that exits cleanly counts as a success.
- Time limit `delai_max` (minutes, 1 to 600, default 30): the whole process group is killed and the run is `delai`
  (timed out). The systemd unit has its own limit a few minutes above.
- Retries: after a failure, timeout or interruption, `reessais` new attempts (0 to 5, default 1), `reessai_min` minutes
  apart (default 20).
- A script can pause its own task by writing `{"pause": "reason"}` to `$ROUTINES_PASSAGE/bilan.json`. It stays paused
  until you resume it.
- One run per task at a time. One local-model run at a time, and only with 8 GB of memory available.
- A run cut by a reboot or a crash is started again when the server starts, if it is less than 48 hours old.
- A schedule has no end date: pause the task or set `actif = false`.

### Budget

There is no money or token budget. The limits are time and the number of retries. The cost of a run is recorded when
Claude Code or opencode reports it, and it is never capped. When a CLI says the subscription usage limit is reached, the
run is marked `limite` and started again after the reset time; with `moteur = "auto"` it switches to a local model at
once if one is already loaded.

### Approval before publishing

- With `sortie = "brouillons"`, the run writes its texts to `brouillons.json`. When it ends, every draft is set to
  `a_valider` (to review) whatever the file said, and drafts of a running task are hidden.
- `publie` refuses any draft that was not approved, and a published draft can no longer change. A draft with a `limite`
  (maximum length) cannot be approved while too long.
- Routines itself publishes nothing. Sending is the job of your own script, which should only read `valides`.

What this does not protect against: "do not publish, send or delete" is an instruction in the prompt. Claude Code and
Antigravity are started with `--dangerously-skip-permissions`, and a script task can do anything your user can. An agent
that ignores the instruction, or follows instructions found in a web page it reads, can act directly, or approve its own
draft through the local API or the files. The approval step organises review; it is not a sandbox. Give a task only the
accounts and keys it needs.

### The page has no login

It listens on `127.0.0.1` by default. It checks the `Host` header and requires an `X-Routines` header on writes, which
limits what other web pages can do from your browser, but anyone who can reach the port can create a task with
instructions of their choice and run it unattended, and can read results and the logs of your user timers. Do not expose
it to a network you do not fully trust. To reach it through a proxy or VPN name, list that name in
`ROUTINES_ALLOWED_HOSTS` and put authentication in front.

## Task sheet

`tasks/<id>.toml`. The field names and stored values are in French (the tool was first written in French).

| Field | Meaning |
|---|---|
| `nom`, `description` | name and description shown in the page |
| `projet`, `dossier` | folder the task runs in: `owner/name` under the projects folder, or a path. Default: this repository |
| `groupe` | project name used by the draft filter |
| `quand` | when: systemd `OnCalendar` expression |
| `rattraper` | run a missed schedule at the next start (default `true`) |
| `moteur` | engine: `auto` (the loaded local model, else Antigravity Gemini Carbon), `haiku`, `sonnet`, `opus`, `agy-hydrogen`, `agy-carbon`, `agy-neon`, `local:<model>`, `openrouter/<publisher>/<model>`, `browser-agents`, `script` |
| `consigne` | instructions for the AI |
| `commande` | command of a `script` task, as a list |
| `profil`, `sites` | browser-agents profile and allowed sites |
| `sortie` | output: `resultat` (a text to read) or `brouillons` (drafts to approve) |
| `notifier` | Telegram: `echec` (on failure, default), `toujours` (always), `jamais` (never; drafts are still reported) |
| `delai_max`, `reessais`, `reessai_min` | time limit and retries, see above |
| `apres`, `apres_max` | tasks to wait for, and for how many minutes (default 90) |
| `actif`, `attente` | not scheduled when `actif = false`; `attente` says why and blocks "Run" |
| `env_fichier` | `KEY=value` file added to the environment of each run |

Words you meet in the code and the commands: `fiche` task sheet, `passage` run, `brouillon` draft, `lancer` run,
`appliquer` apply, `valider` approve, `rejeter` reject, `publie` published, `attente` waiting, `etat` state,
`ok` / `echec` / `delai` / `interrompu` / `en_cours` / `limite` succeeded / failed / timed out / interrupted / running /
usage limit.

## Configuration

| Variable | Default |
|---|---|
| `HOST`, `PORT` | `127.0.0.1`, `8410` |
| `ROUTINES_TACHES`, `ROUTINES_DONNEES` | `./tasks`, `~/.local/share/routines` |
| `ROUTINES_PROJECTS` | `~/repos` |
| `ROUTINES_ADRESSE` | page address used in messages, `http://127.0.0.1:8410` |
| `ROUTINES_ALLOWED_HOSTS`, `ROUTINES_FRAME` | extra accepted `Host` names; origin allowed to frame the page |
| `ROUTINES_TELEGRAM_ENV` | `~/.config/routines/telegram.env` with `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` (or `TELEGRAM_HOME_CHANNEL`) |
| `ROUTINES_BROWSER_AGENTS`, `ROUTINES_BROWSER_AGENTS_URL` | `<projects>/browser-agents`, `http://127.0.0.1:8444` |
| `OPENROUTER_API_KEY` | needed by OpenRouter engines |

Engine for reading sentences, default engine and llama-swap address (default `http://127.0.0.1:8080`) are in
`~/.config/routines/reglages.json`; the first two can be changed in Settings. The service file does not set any of the
variables above: add `Environment=` lines to it if you need them. Timers run with the defaults of your user manager.

## Tests

```bash
python3 -I -m unittest discover -s tests
```

They use temporary folders, a fake `systemctl` and `systemd-run`, and fake CLIs, so no real timer or model is used.
They need Linux with `systemd-analyze`. GitHub Actions runs the same command.

## Design choices

- systemd does the scheduling: timers survive the server, missed runs are caught up, and there is no scheduler process
  to keep alive. The price is that it only works on Linux with systemd.
- Files instead of a database: each run is a folder with JSON, Markdown and a log, readable without the tool.
- Standard library only, and a page in plain JavaScript with one vendored file (`marked`, MIT).
- The browser can only send ids, known actions and a short list of fields. Commands and folders are added by editing a
  sheet.
- Coding agent CLIs do the work instead of an API client, so tasks get their tools and your subscription. The price is
  the permission flag described above and output formats that can change.

## Known limits

- One user, one machine, no authentication.
- No money budget and no goal check.
- Model names are hard-coded in `ia.py` and will age. The engine picker of the page does not list the Claude engines;
  write them in the sheet. Sentences and new tasks use Antigravity by default: to use Claude, set `lecture` and
  `moteur_defaut` in `reglages.json` (for example `"sonnet"`).
- The usage-limit detection reads the wording of the CLI messages and breaks if it changes.
- Telegram is the only notification channel.

## Licence

MIT, see [LICENSE](LICENSE). `web/vendor/marked.min.js` is under its own MIT licence in `web/vendor/`, the Inter font in `web/fonts/` under the SIL Open
Font License.
