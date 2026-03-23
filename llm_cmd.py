import click
import llm
import os
import platform
import subprocess
import sys
from prompt_toolkit import PromptSession
from prompt_toolkit.lexers import PygmentsLexer
from prompt_toolkit.patch_stdout import patch_stdout
from pygments.lexers.shell import BashLexer

SYSTEM_PROMPT = """
Return only the command to be executed as a raw string, no string delimiters
wrapping it, no yapping, no markdown, no fenced code blocks, what you return
will be passed to subprocess.check_output() directly.
Match the current operating system and shell conventions. Prefer commands that
work on the user's platform and avoid commands from other operating systems.
For example, on macOS prefer 'open' over 'xdg-open'.
For example, if the user asks: undo last git commit
You return only: git reset --soft HEAD~1
""".strip()

FIX_SYSTEM_PROMPT = """
You fix shell commands that just failed.
Return only the corrected command to be executed as a raw string, no string
delimiters, no explanation, no markdown, no fenced code blocks.
Use the failed command, exit status, operating system, shell, and captured
command output to infer the most likely fix.
Prefer the smallest correction that addresses the failure.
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


def build_fix_prompt(command, output, exit_code, hint=None):
    prompt = (
        "The following shell command failed. Return a corrected command only.\n\n"
        f"Failed command:\n{command}\n\n"
        f"Exit status: {exit_code}\n\n"
        f"Captured output:\n{output}"
    )
    if hint:
        prompt = f"{prompt}\n\nAdditional user instruction:\n{hint}"
    return prompt


@llm.hookimpl
def register_commands(cli):
    @cli.command()
    @click.argument("args", nargs=-1)
    @click.option("-m", "--model", default=None, help="Specify the model to use")
    @click.option("-s", "--system", help="Custom system prompt")
    @click.option("--key", help="API key to use")
    def cmd(args, model, system, key):
        """Generate and execute commands in your shell"""
        prompt = " ".join(args)
        model_obj = get_model(model, key)
        result = model_obj.prompt(
            prompt,
            system=contextual_system_prompt(system or SYSTEM_PROMPT),
        )
        interactive_exec(str(result))

    @cli.command()
    @click.option("--command", required=True, help="The command that failed")
    @click.option("--exit-code", default=1, type=int, help="Exit status from the failed command")
    @click.option("--output", default=None, help="Captured stdout/stderr from the failed command")
    @click.option(
        "--output-file",
        type=click.Path(exists=True, dir_okay=False, readable=True),
        help="Path to a file containing captured stdout/stderr",
    )
    @click.option("--hint", default=None, help="Additional user guidance for the corrected command")
    @click.option("-m", "--model", default=None, help="Specify the model to use")
    @click.option("-s", "--system", help="Custom system prompt")
    @click.option("--key", help="API key to use")
    def fix(command, exit_code, output, output_file, hint, model, system, key):
        """Fix a shell command that just failed"""
        if output_file:
            with open(output_file) as fp:
                output = fp.read()
        if output is None and not sys.stdin.isatty():
            output = sys.stdin.read()
        output = output or ""
        model_obj = get_model(model, key)
        result = model_obj.prompt(
            build_fix_prompt(command, output, exit_code, hint=hint),
            system=contextual_system_prompt(system or FIX_SYSTEM_PROMPT),
        )
        interactive_exec(str(result))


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
    try:
        output = subprocess.check_output(
            edited_command, shell=True, stderr=subprocess.STDOUT
        )
        print(output.decode())
    except subprocess.CalledProcessError as e:
        print(f"Command failed with error (exit status {e.returncode}): {e.output.decode()}")
