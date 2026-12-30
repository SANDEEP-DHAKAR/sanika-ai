"""Runs a short list of developer commands. Every single one is shown and confirmed first."""

import os
import re
import shlex
import shutil
import subprocess
import threading
import time
from pathlib import Path

import psutil
from pydantic import Field

from app.tools.base import Args, Plan, Question, Tool, ToolError, Turn
from app.tools.places import Places

PROGRAMS = {"python", "py", "pytest", "pip", "git", "node", "npm", "npx",
            "ipconfig", "ping", "tasklist", "systeminfo"}
SECONDS = 120
MAX_OUTPUT = 4_000
_SECRET_NAME = re.compile(r"(?i)key|token|password|secret|credential|^sanika_")
_INSTALLS = re.compile(r"(?i)\b(?:install|add|update|upgrade|npx|uninstall|ci|i)\b")
_RISKY_GIT = re.compile(r"(?i)\b(?:push|reset|clean|checkout|restore|rebase|branch|stash|rm)\b")


class CommandArgs(Args):
    command: str = Field(description="One program with its arguments. No pipes or &&.")
    folder: str = Field(description="Folder to run it in")


def split(command: str) -> list[str]:
    lexer = shlex.shlex(command, posix=True, punctuation_chars=False)
    lexer.whitespace_split = True
    lexer.escape = ""  # a backslash is part of a Windows path
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError:
        raise ToolError("The quotes in this command do not match.") from None


def locate(program: str, folder: Path) -> str:
    name = program.casefold().removesuffix(".exe").removesuffix(".cmd")
    if name not in PROGRAMS:
        raise ToolError(f"'{program}' is not on the list. Possible: {', '.join(sorted(PROGRAMS))}.")
    if name in ("python", "py", "pytest", "pip"):  # prefer the project's own Python
        for environment in (".venv", "venv"):
            own = folder / environment / "Scripts" / f"{'python' if name == 'py' else name}.exe"
            if own.is_file():
                return str(own)
    found = shutil.which(name)
    if not found:
        raise ToolError(f"'{name}' is not installed on this PC.")
    return found


class CommandTools:
    def __init__(self, places: Places) -> None:
        self._places = places

    def tools(self) -> list[Tool]:
        if not self._places.folders():
            return []
        return [Tool("run_command", "Run a developer command such as python, pytest, git or npm in an "
                     "allowed folder and get its output.", CommandArgs, self._run,
                     "Running the command", True)]

    def _run(self, args: CommandArgs, _turn: Turn) -> Plan:
        parts = split(args.command)
        if not parts or "\n" in args.command:
            raise ToolError("Give exactly one command.")
        folder = self._places.find(args.folder)
        if not folder.is_dir():
            raise ToolError("That is not a folder.")
        program = locate(parts[0], folder)
        if program.casefold().endswith((".cmd", ".bat")) and re.search(r'[&|<>^%!"]', " ".join(parts[1:])):
            raise ToolError("This command contains characters that are not allowed.")
        warning = "It can do anything that program can do on this PC."
        if _INSTALLS.search(args.command):
            warning = "This may download and install software."
        elif parts[0].casefold() == "git" and _RISKY_GIT.search(args.command):
            warning = "This may publish or discard work."
        return Plan(lambda stop: self._execute([program, *parts[1:]], folder, stop),
                    Question("Run this command?",
                             f"{subprocess.list2cmdline(parts)}\n\nProgram: {program}\nFolder: {folder}",
                             "Run", warning), args.command)

    @staticmethod
    def _execute(command: list[str], folder: Path, stop: threading.Event) -> str:
        environment = {k: v for k, v in os.environ.items() if not _SECRET_NAME.search(k)}
        environment |= {"PYTHONIOENCODING": "utf-8", "NO_COLOR": "1", "GIT_TERMINAL_PROMPT": "0"}
        process = subprocess.Popen(
            command, cwd=folder, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
        output = bytearray()

        def collect() -> None:
            while chunk := process.stdout.read1(65536):
                output.extend(chunk)
                del output[:-200_000]
        reader = threading.Thread(target=collect, daemon=True)
        reader.start()
        end, reason = time.monotonic() + SECONDS, ""
        while process.poll() is None:
            if stop.wait(0.05):
                reason = "Stopped by the user."
            elif time.monotonic() > end:
                reason = f"Stopped after {SECONDS} seconds."
            if reason:
                kill_tree(process.pid)
                break
        process.wait(5)
        reader.join(2)
        text = bytes(output).decode("utf-8", "replace").replace("\r\n", "\n").strip()
        if len(text) > MAX_OUTPUT:
            text = "[earlier output left out]\n" + text[-MAX_OUTPUT:]
        return f"{reason or f'Exit code {process.returncode}.'}\n{text or 'No output.'}"


def kill_tree(pid: int) -> None:
    try:
        parent = psutil.Process(pid)
        for process in [*parent.children(recursive=True), parent]:
            try:
                process.kill()
            except psutil.NoSuchProcess:
                pass
    except psutil.NoSuchProcess:
        pass
