# Engines

An engine is one `[engines.<name>]` table of the config. None is configured by default.
[examples/engines.toml](../examples/engines.toml) has entries for Claude Code, Antigravity, a local model behind
llama-swap (through `pi`), OpenRouter (through `opencode`) and a fallback: copy the ones you use.

A task names an engine with `engine = "<name>"`. Two separate calls exist: the agent command does a task with its tools;
the answer call returns one text with no tools and is used to read the sentence of a new task. An engine without an
answer call is refused there.

| Key | Meaning |
|---|---|
| `label` | name shown in the page |
| `command` | agent command, a list. The instructions go to stdin |
| `stdin` | `text` (default) or `agy-stream` |
| `parser` | how the output is read: `text` (default), `claude-json`, `agy-stream`, `opencode-json`. The Claude and Antigravity parsers recognise subscription usage limits |
| `env` | variables added to the agent command |
| `answer_command` | the call without tools, a list |
| `answer_stdin`, `answer_env`, `answer_files`, `answer_cwd` | its stdin format, variables, files written in its folder, and folder (`empty` or `tmp`) |
| `answer_url`, `answer_body` | the call without tools on an OpenAI compatible endpoint; `{local_url}` is the llama-swap address |
| `type = "openai"`, `base_url`, `model` | an engine that is only an endpoint |
| `type = "fallback"`, `order`, `on_limit`, `answer_on_limit` | the first available engine of a list. `@local-loaded` is the model llama-swap already holds, `@local-selector` the llama-swap alias in `local_selector` |
| `match`, `prefix` | a family of keys: a regular expression with a `model` group |
| `family`, `listed`, `subscription`, `local`, `free` | grouping in the engine menu, whether it is offered there, billing and cost |
| `api_key_env`, `api_key_glob` | variable that holds the key; a file per project searched from the task folder upwards |

Placeholders in `command`: `{run_dir}`, `{task_dir}`, `{run_dir_json}`, `{task_dir_json}`, `{model}`, `{key}`.
In `answer_command`: `{system}`, `{empty_dir}`, `{empty_dir_json}`, `{model}`, `{key}`.

Top level keys next to the engines: `reading_engine`, `default_engine`, `engine_aliases` (`{ "old" = "new" }`) and the
`[favorites]` table (`"<engine key>" = "label"`).
