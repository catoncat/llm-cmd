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
llm cmd continue --command "git sttus" --exit-code 1 --output "git: 'sttus' is not a git command"
llm cmd continue --command "git reset --soft HEAD~2" --exit-code 0 --hint "撤回"
```

To choose the next command after a previous command, use `llm cmd continue`:

```bash
llm cmd continue --command "git sttus" --exit-code 1 --output "git: 'sttus' is not a git command"
llm cmd continue --command "git reset --soft HEAD~2" --exit-code 0 --hint "撤回"
llm cmd continue --command "scp file server:/tmp/" --exit-code 0 --hint "改成 rsync"
```

This makes it possible to build a shell `fuck` function that captures the previous command context and asks `llm-cmd` for the next command to run.

## The system prompt

This is the prompt used by this tool:

> Return only the command to be executed as a raw string, no string delimiters
wrapping it, no yapping, no markdown, no fenced code blocks, what you return
will be passed to subprocess.check_output() directly.
>
> For example, if the user asks: undo last git commit
>
> You return only: git reset --soft HEAD~1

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
