import click
import llm
import os
import platform
import re
import shlex
import subprocess
import sys
from llm.utils import extract_fenced_code_block
from prompt_toolkit import PromptSession
from prompt_toolkit.lexers import PygmentsLexer
from prompt_toolkit.patch_stdout import patch_stdout
from pygments.lexers.shell import BashLexer

CMD_CONTEXT_SETTINGS = {
    "ignore_unknown_options": True,
    "allow_extra_args": True,
    "allow_interspersed_args": False,
}

SHELL_STATE_COMMANDS = {
    ".",
    "alias",
    "cd",
    "declare",
    "dirs",
    "export",
    "hash",
    "popd",
    "pushd",
    "readonly",
    "rehash",
    "set",
    "setopt",
    "source",
    "typeset",
    "ulimit",
    "umask",
    "unalias",
    "unset",
    "unsetopt",
}

SYSTEM_PROMPT = """
Return exactly one Markdown fenced code block containing only the shell command
to be executed.
Do not include prose, explanations, or extra text before or after the code
block.
Match the current operating system and shell conventions. Prefer commands that
work on the user's platform and avoid commands from other operating systems.
For example, on macOS prefer 'open' over 'xdg-open'.
For example, if the user asks: undo last git commit
You return exactly:
```bash
git reset --soft HEAD~1
```
""".strip()

CONTINUE_SYSTEM_PROMPT = """
You help the user choose the next shell command after a previous command has
already been attempted.
Return exactly one Markdown fenced code block containing only the next command
to be executed.
Do not include prose, explanations, or extra text before or after the code
block.
Use the previous command, exit status, operating system, shell, captured
command output, and any additional user instruction to infer the most useful
next command.
Your job is to continue the user's intent, not to mechanically transform the
previous command.
Choose the behavior that best fits the situation:
- if the previous command failed, propose a likely correction
- if the previous command succeeded but the user wants a different outcome,
  propose an undo, mitigation, or follow-up command
- if the previous command cannot be safely reversed, prefer the safest useful
  mitigation rather than inventing a fragile rollback
- if the user is clearly asking to retry or continue, return the best next step
Do not repeat the previous command unless the context strongly indicates that
re-running it is the best next step.
Preserve the user's original intent.
Match the current operating system and shell conventions. Prefer commands that
work on the user's platform and avoid commands from other operating systems.
For example, on macOS prefer 'open' over 'xdg-open'.
""".strip()


def get_model(model, key):
    from llm.cli import get_default_model

    model_id = model or get_default_model()
    model_obj = llm.get_model(model_id)
    if model_obj.needs_key:
        model_obj.key = llm.get_key(key, model_obj.needs_key, model_obj.key_env_var)
    return model_obj


def contextual_system_prompt(system_prompt):
    current_system = platform.system()
    current_shell = os.environ.get("SHELL", "")
    return (
        f"{system_prompt}\n"
        f"Current operating system: {current_system}.\n"
        f"Current shell: {current_shell}."
    )


def execution_shell():
    if os.name == "nt":
        return os.environ.get("COMSPEC")
    return os.environ.get("SHELL")


def build_continue_prompt(command, output, exit_code, hint=None):
    prompt = (
        "The following shell command has already been attempted. Return only the next command to run.\n\n"
        f"Current working directory:\n{os.getcwd()}\n\n"
        f"Git context:\n{get_git_context()}\n\n"
        f"Previous command:\n{command}\n\n"
        f"Exit status: {exit_code}\n\n"
        f"Captured output:\n{output}"
    )
    if hint:
        prompt = f"{prompt}\n\nAdditional user instruction:\n{hint}"
    return prompt


def command_common_options(function):
    function = click.option(
        "-o",
        "--option",
        "model_options",
        type=(str, str),
        multiple=True,
        help="Model option to pass through, for example -o reasoning_effort high",
    )(function)
    function = click.option("-m", "--model", default=None, help="Specify the model to use")(function)
    function = click.option("-s", "--system", help="Custom system prompt")(function)
    function = click.option("--key", help="API key to use")(function)
    return function


def previous_command_options(function):
    function = click.option(
        "--output-file",
        type=click.Path(exists=True, dir_okay=False, readable=True),
        help="Path to a file containing captured stdout/stderr",
    )(function)
    function = click.option("--output", default=None, help="Captured stdout/stderr from the command")(function)
    function = click.option("--exit-code", type=int, help="Exit status from the command")(function)
    function = click.option("--command", required=True, help="The command to analyze")(function)
    return function


def resolve_output(output, output_file):
    if output_file:
        with open(output_file) as fp:
            output = fp.read()
    if output is None and not sys.stdin.isatty():
        output = sys.stdin.read()
    return output or ""


def run_git_command(args):
    try:
        completed = subprocess.run(
            ["git", *args],
            capture_output=True,
            text=True,
            check=True,
        )
        return completed.stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def get_git_context():
    root = run_git_command(["rev-parse", "--show-toplevel"])
    if not root:
        return "Not in a git repository."

    branch = run_git_command(["rev-parse", "--abbrev-ref", "HEAD"]) or "unknown"
    status = run_git_command(["status", "--short"])
    if status:
        status_lines = status.splitlines()
        preview = "\n".join(status_lines[:20])
        if len(status_lines) > 20:
            preview = f"{preview}\n..."
    else:
        preview = "clean working tree"

    return (
        f"Git repository root: {root}\n"
        f"Current branch: {branch}\n"
        f"Git status:\n{preview}"
    )


def extract_command(text):
    text = text.strip()
    extracted = extract_fenced_code_block(text)
    if extracted is not None:
        return extracted.strip()
    if "\n" not in text and "```" not in text:
        return text
    raise click.ClickException(
        "Model did not return a single fenced code block or raw command. "
        "Retry with a stronger instruction-following model or override --system."
    )


def prompt_options(model_options):
    options = {}
    for key, value in model_options:
        options[key] = value
    return options


def write_state_file(env_var, content):
    path = os.environ.get(env_var)
    if not path:
        return
    with open(path, "w", encoding="utf-8") as fp:
        fp.write(content)


def leading_command_name(command):
    stripped = command.strip()
    if not stripped:
        return None
    if re.match(r"^\.\s", stripped):
        return "."
    try:
        tokens = shlex.split(stripped, posix=True)
    except ValueError:
        return None
    assignment_re = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")
    while tokens and assignment_re.match(tokens[0]):
        tokens.pop(0)
    if not tokens:
        return None
    return tokens[0]


def should_eval_in_parent_shell(command):
    command_name = leading_command_name(command)
    return command_name in SHELL_STATE_COMMANDS


def handoff_to_parent_shell(command):
    eval_file = os.environ.get("LLM_CMD_EVAL_FILE")
    if eval_file:
        with open(eval_file, "w", encoding="utf-8") as fp:
            fp.write(command)
        return 0
    print(
        "This command changes shell state and must be evaluated by your shell "
        "integration to take effect:",
        file=sys.stderr,
    )
    print(command, file=sys.stderr)
    print(
        "Install the llm shell wrapper from README.md or reload ~/.zshenv.",
        file=sys.stderr,
    )
    return 1


def run_continue(command, exit_code, output, output_file, hint, model, system, key, model_options):
    model_obj = get_model(model, key)
    result = model_obj.prompt(
        build_continue_prompt(
            command,
            resolve_output(output, output_file),
            exit_code if exit_code is not None else 0,
            hint=hint,
        ),
        system=contextual_system_prompt(system or CONTINUE_SYSTEM_PROMPT),
        **prompt_options(model_options),
    )
    execution_exit_code = interactive_exec(extract_command(str(result)))
    if execution_exit_code:
        raise click.exceptions.Exit(execution_exit_code)


@click.command(name="continue")
@click.option("--hint", default=None, help="Additional user guidance for the next command")
@previous_command_options
@command_common_options
def continue_cli(command, exit_code, output, output_file, hint, model_options, model, system, key):
    """Choose the next command after a previous command"""
    run_continue(command, exit_code, output, output_file, hint, model, system, key, model_options)


def should_dispatch_continue(args):
    return bool(args) and args[0] == "continue" and (
        len(args) == 1 or args[1].startswith("-")
    )


def invoke_continue(args, model, system, key, model_options):
    default_map = {}
    if model_options:
        default_map["model_options"] = list(model_options)
    if model is not None:
        default_map["model"] = model
    if system is not None:
        default_map["system"] = system
    if key is not None:
        default_map["key"] = key

    parent_ctx = click.get_current_context(silent=True)
    info_name = "continue"
    if parent_ctx is not None:
        info_name = f"{parent_ctx.command_path} continue"
    ctx = continue_cli.make_context(
        info_name,
        list(args),
        default_map=default_map or None,
    )
    with ctx:
        return continue_cli.invoke(ctx)


@llm.hookimpl
def register_commands(cli):
    @cli.command(context_settings=CMD_CONTEXT_SETTINGS)
    @click.argument("args", nargs=-1, type=click.UNPROCESSED)
    @command_common_options
    def cmd(args, model_options, model, system, key):
        """Generate and execute commands in your shell.

        Use "llm cmd continue --help" for previous-command mode.
        """
        if should_dispatch_continue(args):
            invoke_continue(args[1:], model, system, key, model_options)
            return
        prompt = " ".join(args)
        model_obj = get_model(model, key)
        result = model_obj.prompt(
            prompt,
            system=contextual_system_prompt(system or SYSTEM_PROMPT),
            **prompt_options(model_options),
        )
        execution_exit_code = interactive_exec(extract_command(str(result)))
        if execution_exit_code:
            raise click.exceptions.Exit(execution_exit_code)


def interactive_exec(command):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        edited_command = command
    else:
        session = PromptSession(lexer=PygmentsLexer(BashLexer))
        with patch_stdout():
            if '\n' in command:
                print("Multiline command - Meta-Enter or Esc Enter to execute")
                edited_command = session.prompt("> ", default=command, multiline=True)
            else:
                edited_command = session.prompt("> ", default=command)
    if should_eval_in_parent_shell(edited_command):
        return handoff_to_parent_shell(edited_command)
    run_kwargs = {
        "shell": True,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "text": True,
    }
    shell = execution_shell()
    if shell:
        run_kwargs["executable"] = shell
    completed = subprocess.run(edited_command, **run_kwargs)
    combined_output = completed.stdout or ""

    write_state_file("LLM_CMD_LAST_COMMAND_FILE", edited_command)
    write_state_file("LLM_CMD_LAST_EXIT_CODE_FILE", str(completed.returncode))
    write_state_file("LLM_CMD_LAST_OUTPUT_FILE", combined_output)

    if completed.returncode == 0:
        if combined_output:
            print(combined_output, end="" if combined_output.endswith("\n") else "\n")
    else:
        print(
            f"Command failed with error (exit status {completed.returncode}): "
            f"{combined_output}",
            end="" if combined_output.endswith("\n") else "\n",
        )
    return completed.returncode
