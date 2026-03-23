# llm-cmd

[![PyPI](https://img.shields.io/pypi/v/llm-cmd.svg)](https://pypi.org/project/llm-cmd/)
[![Changelog](https://img.shields.io/github/v/release/simonw/llm-cmd?include_prereleases&label=changelog)](https://github.com/simonw/llm-cmd/releases)
[![Tests](https://github.com/simonw/llm-cmd/actions/workflows/test.yml/badge.svg)](https://github.com/simonw/llm-cmd/actions/workflows/test.yml)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](https://github.com/simonw/llm-cmd/blob/main/LICENSE)

Use LLM to generate and execute commands in your shell

This checkout includes local enhancements on top of the upstream project:

- `llm cmd continue` chooses the next command after a previous command
- the continue prompt handles failed-command repair, undo, mitigation, retry, and follow-up in one pass
- non-interactive shells can use `llm cmd` and `llm cmd continue` without the editable prompt
- a zsh `fuck` function can forward the previous command context to `llm cmd continue`

For background on the original project see [llm cmd undo last git commit—a new plugin for LLM](https://simonwillison.net/2024/Mar/26/llm-cmd/)

## Installation

Install this plugin in the same environment as [LLM](https://llm.datasette.io/).

From PyPI:
```bash
llm install llm-cmd
```

From a local checkout of this modified version:
```bash
llm install -e /path/to/llm-cmd
```

If your `llm` was installed with Homebrew, this local-path install is the recommended way to load the plugin into LLM's plugin environment.

## Usage

This command could be **very dangerous**. Do not use this unless you are confident you understand what it does and are sure you could spot if it is likely to do something dangerous.

Run `llm cmd` like this:

```bash
llm cmd undo last git commit
```
It will use your [default model](https://llm.datasette.io/en/stable/setup.html#setting-a-custom-default-model) to generate the corresponding shell command.

This will then be displayed in your terminal ready for you to edit it, or hit `<enter>` to execute the prompt.

If the command doesnt't look right, hit `Ctrl+C` to cancel.

In non-interactive shells such as Codex or Claude Code shell execution, `llm cmd` skips the editable prompt and executes the generated command directly. This makes patterns like these work in agent shells:

```bash
llm cmd "check last 3 commits"
llm cmd -m gpt-5 -o reasoning_effort high "initialize git and commit all files"
llm cmd continue --command "git sttus" --exit-code 1 --output "git: 'sttus' is not a git command"
llm cmd continue -m gpt-5.4 -o reasoning_effort medium --command "git reset --soft HEAD~2" --exit-code 0 --hint "撤回"
```

For shell-state commands such as `cd`, `export`, or `source`, install the shell wrapper below so `llm cmd` can hand those commands back to your current shell instead of a subprocess.

To choose the next command after a previous command, use `llm cmd continue`:

```bash
llm cmd continue --command "git sttus" --exit-code 1 --output "git: 'sttus' is not a git command"
llm cmd continue --command "git reset --soft HEAD~2" --exit-code 0 --hint "撤回"
llm cmd continue --command "scp file server:/tmp/" --exit-code 0 --hint "改成 rsync"
```

This makes it possible to build a shell `fuck` function that captures the previous command context and asks `llm-cmd` for the next command to run.

You can pass model options through with `-o/--option`, using the same option names supported by `llm prompt`:

```bash
llm cmd -m gpt-5 -o reasoning_effort high "initialize git and commit all files"
llm cmd continue -m gpt-5.4 -o reasoning_effort medium --command "git sttus" --exit-code 1
```

## Configuration

The recommended configuration path is to reuse LLM's built-in settings rather than introducing separate `llm-cmd` configuration:

1. Set your default model with `llm models default MODEL_ID`.
2. Set stable defaults with `llm models options set MODEL reasoning_effort VALUE`.
3. Use `llm cmd -o ...` or `llm cmd continue -o ...` only for one-off overrides.

For example:

```bash
llm models default gpt-5.4-mini
llm models options set gpt-5.4-mini reasoning_effort low
llm cmd -o reasoning_effort high "design a careful multi-step migration"
```

If you route a custom OpenAI-compatible model through `extra-openai-models.yaml`, set defaults using the configured `model_id`, not `model_name`. For example, if your extra model overrides `gpt` like this:

```yaml
- model_name: your-upstream-model-name
  model_id: gpt
  api_base: https://example.invalid/v1
```

then the matching default option is:

```bash
llm models options set gpt reasoning_effort low
```

## Claude Code and Codex

Both Claude Code and Codex typically run shell commands in non-interactive shells. In this checkout, `llm cmd` and `llm cmd continue` detect that mode, skip the editable prompt, and execute the generated command directly.

Claude Code examples:

```bash
! llm cmd "check last 3 commits"
! llm cmd continue --command "git sttus" --exit-code 1 --output "git: 'sttus' is not a git command"
```

Codex examples:

```bash
! llm cmd "open current folder"
! llm cmd continue --command "git reset --soft HEAD~2" --exit-code 0 --hint "撤回"
```

If you want `llm cmd "go to Desktop"` to make `cd ~/Desktop` take effect in the current shell, add this `llm()` wrapper to a file sourced by both `~/.zshrc` and `~/.zshenv`:

```zsh
llm() {
  emulate -L zsh
  setopt pipefail no_aliases

  if [[ "$1" != "cmd" ]]; then
    command llm "$@"
    return $?
  fi

  local eval_file rc eval_command
  eval_file="$(mktemp "${TMPDIR:-/tmp}/llm-cmd-eval.XXXXXX")" || return 1

  LLM_CMD_EVAL_FILE="$eval_file" command llm "$@"
  rc=$?

  if [[ -s "$eval_file" ]]; then
    eval_command="$(cat "$eval_file")"
    rm -f "$eval_file"

    eval "$eval_command"
    rc=$?

    print -rn -- "$eval_command" >| "$LLM_CMD_LAST_COMMAND_FILE"
    print -rn -- "$rc" >| "$LLM_CMD_LAST_EXIT_CODE_FILE"
    : >| "$LLM_CMD_LAST_OUTPUT_FILE"
  else
    rm -f "$eval_file"
  fi

  return $rc
}
```

If you also want natural-language fallback for unknown commands in zsh, move the handler into that same shared file so interactive and non-interactive shells can both see it:

```zsh
# ~/.zsh_command_not_found.zsh
command_not_found_handler() {
  if command -v llm >/dev/null 2>&1; then
    llm cmd "$@"
    return $?
  fi

  print -u2 -- "zsh: command not found: $1"
  return 127
}
```

```zsh
# ~/.zshrc
[ -f "$HOME/.zsh_command_not_found.zsh" ] && source "$HOME/.zsh_command_not_found.zsh"
```

```zsh
# ~/.zshenv
[ -f "$HOME/.zsh_command_not_found.zsh" ] && . "$HOME/.zsh_command_not_found.zsh"
```

A matching `fuck` function can forward the previous command, exit status, and captured output into `llm cmd continue`:

```zsh
export LLM_CMD_LAST_OUTPUT_FILE="${TMPDIR:-/tmp}/llm-cmd-last-output.txt"
export LLM_CMD_LAST_COMMAND_FILE="${TMPDIR:-/tmp}/llm-cmd-last-command.txt"
export LLM_CMD_LAST_EXIT_CODE_FILE="${TMPDIR:-/tmp}/llm-cmd-last-exit-code.txt"

_llm_cmd_capture_last_command() {
  _llm_cmd_previous_command="${_llm_cmd_current_command:-}"
  _llm_cmd_current_command="$1"
}

_llm_cmd_capture_last_status() {
  _llm_cmd_last_exit_code="$?"
}

_llm_cmd_use_recorded_state() {
  [[ "${_llm_cmd_previous_command:-}" == fuck* || "${_llm_cmd_previous_command:-}" == llm\ cmd* ]]
}

if [[ -o interactive ]]; then
  autoload -Uz add-zsh-hook
  add-zsh-hook preexec _llm_cmd_capture_last_command
  add-zsh-hook precmd _llm_cmd_capture_last_status
fi

fuck() {
  emulate -L zsh
  setopt pipefail no_aliases

  local cmd exit_code output tmp_output tmp_command tmp_exit_code first_word hint
  tmp_output="$LLM_CMD_LAST_OUTPUT_FILE"
  tmp_command="$LLM_CMD_LAST_COMMAND_FILE"
  tmp_exit_code="$LLM_CMD_LAST_EXIT_CODE_FILE"
  if _llm_cmd_use_recorded_state; then
    cmd="$(cat "$tmp_command" 2>/dev/null)"
    exit_code="$(cat "$tmp_exit_code" 2>/dev/null)"
    output="$(cat "$tmp_output" 2>/dev/null)"
  else
    cmd="${_llm_cmd_previous_command:-$(fc -ln -2 | head -n 1 | sed 's/^[[:space:]]*//')}"
    exit_code="${_llm_cmd_last_exit_code:-0}"
  fi
  first_word="${cmd%%[[:space:]]*}"
  hint="$*"

  if [[ -z "$cmd" ]]; then
    print -u2 -- "No previous command found"
    return 1
  fi

  if [[ "$cmd" == "fuck" ]]; then
    print -u2 -- "No command available before fuck"
    return 1
  fi

  if ! _llm_cmd_use_recorded_state; then
    if ! whence -w -- "$first_word" >/dev/null 2>&1; then
      output="zsh: command not found: $first_word"
    elif [[ "$exit_code" -eq 0 ]]; then
      output="Command succeeded with no captured output."
    else
      output=$(eval "$cmd" 2>&1 >/dev/null)
    fi
  elif [[ -z "$output" ]]; then
    output="Command succeeded with no captured output."
  fi

  {
    print -r -- "$output"
  } >| "$tmp_output"

  llm cmd continue --command "$cmd" --exit-code "${exit_code:-0}" --output-file "$tmp_output" --hint "$hint"
}
```

After updating the shell function, reload your shell configuration with `source ~/.zshenv` or open a new terminal session before testing `fuck` again.

## The system prompt

This tool asks the model to return a single fenced code block, then extracts it
the same way `llm prompt -x` extracts fenced code blocks.

For example, if the user asks: undo last git commit

```bash
git reset --soft HEAD~1
```

## Development

To set up this plugin locally, first checkout the code. Then create a new virtual environment:
```bash
cd llm-cmd
python3 -m venv venv
source venv/bin/activate
```
Now install the dependencies and test dependencies:
```bash
llm install -e '.[test]'
```
To run the tests:
```bash
pytest
```
