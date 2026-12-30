"""Find, read, write and organise files, and change code with approval."""

import difflib
import json
import time
import uuid
from pathlib import Path

from PySide6.QtCore import QFile
from pydantic import Field

from app.tools.base import Args, Plan, Question, Tool, ToolError, Turn
from app.tools.places import Places

READ_CHARS = 4_500
MAX_FILE = 1_000_000  # bytes
MAX_FOUND = 40
SEARCH_SECONDS = 8
KEEP_BACKUPS = 100
# Opened with their usual app. Nothing that can run as a program.
OPENABLE = {".txt", ".md", ".pdf", ".csv", ".json", ".log", ".docx", ".xlsx", ".pptx", ".png", ".jpg",
            ".jpeg", ".gif", ".webp", ".bmp", ".mp3", ".wav", ".m4a", ".mp4", ".mkv", ".mov"}


class ListArgs(Args):
    path: str = Field(default="", description="Empty for the allowed folders")


class FindArgs(Args):
    words: str = Field(description="Words in the file or folder name")
    inside: bool = Field(default=False, description="Search the text inside files instead")


class ReadArgs(Args):
    path: str
    start_line: int = Field(default=1, ge=1)


class PathArgs(Args):
    path: str


class WriteArgs(Args):
    path: str
    content: str


class EditArgs(Args):
    path: str
    old: str = Field(description="Exact text to replace, found once in the file")
    new: str


class MoveArgs(Args):
    source: str
    target: str = Field(description="New full path or name")


class NoArgs(Args):
    pass


def read_text(path: Path) -> tuple[str, str]:
    """The text and its encoding. Line endings are kept as they are."""
    if not path.is_file():
        raise ToolError(f"{path} is not a file.")
    if path.stat().st_size > MAX_FILE:
        raise ToolError("The file is larger than 1 MB, which is too big to read.")
    raw = path.read_bytes()
    if b"\0" in raw:
        raise ToolError("That is not a text file.")
    encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
    try:
        return raw.decode(encoding), encoding
    except UnicodeDecodeError:
        raise ToolError("The text encoding of this file is not supported.") from None


def difference(before: str, after: str, name: str) -> str:
    return "\n".join(difflib.unified_diff(
        before.splitlines(), after.splitlines(), f"{name} (now)", f"{name} (new)", lineterm=""))


class FileTools:
    def __init__(self, places: Places, backups: Path) -> None:
        self._places, self._backups = places, backups

    def tools(self) -> list[Tool]:
        if not self._places.folders():
            return []
        return [
            Tool("list_folder", "List a folder.", ListArgs, self._list, "Looking in the folder", True),
            Tool("find_files", "Search the allowed folders by name or by text inside.", FindArgs,
                 self._find, "Searching files", True),
            Tool("read_file", "Read a text or code file. Read before editing.", ReadArgs, self._read,
                 "Reading the file", True),
            Tool("create_file", "Create a new text or code file.", WriteArgs, self._create,
                 "Preparing the file"),
            Tool("edit_file", "Replace one piece of text in a file.", EditArgs, self._edit,
                 "Preparing the change"),
            Tool("undo_change", "Undo the last file change made by you.", NoArgs, self._undo,
                 "Preparing the undo"),
            Tool("create_folder", "Create a folder.", PathArgs, self._new_folder, "Creating the folder"),
            Tool("move_file", "Move or rename a file or folder.", MoveArgs, self._move, "Moving"),
            Tool("delete_file", "Move a file or folder to the Recycle Bin.", PathArgs, self._delete,
                 "Preparing to delete"),
            Tool("open_file", "Show a document, picture or media file to the user. To read it yourself use read_file.", PathArgs,
                 self._open, "Opening the file"),
        ]

    # Looking

    def _list(self, args: ListArgs, _turn: Turn) -> Plan:
        if not args.path.strip():
            return Plan(lambda _s: "Allowed folders:\n" + "\n".join(
                map(str, self._places.folders())), None)
        folder = self._places.find(args.path)
        if not folder.is_dir():
            raise ToolError("That is a file, not a folder.")

        def run(_stop) -> str:
            items = sorted(folder.iterdir(), key=lambda p: (p.is_file(), p.name.casefold()))
            lines = [f"{p.name}/" if p.is_dir() else f"{p.name}  {self._size(p)}" for p in items[:100]]
            more = f"\nand {len(items) - 100} more" if len(items) > 100 else ""
            return f"{folder}\n" + ("\n".join(lines) or "empty") + more
        return Plan(run, None, str(folder))

    @staticmethod
    def _size(path: Path) -> str:
        try:
            size = path.stat().st_size
        except OSError:
            return "?"
        return f"{size} B" if size < 1024 else f"{size / 1024:.0f} KB" if size < 1024**2 else (
            f"{size / 1024**2:.1f} MB")

    def _find(self, args: FindArgs, _turn: Turn) -> Plan:
        words = args.words.casefold().split()
        if not words:
            raise ToolError("Say what to search for.")

        def run(stop) -> str:
            end, found, note = time.monotonic() + SEARCH_SECONDS, [], ""
            for path in self._places.walk():
                if stop.is_set() or time.monotonic() > end or len(found) >= MAX_FOUND:
                    note = "\nThere may be more."
                    break
                if args.inside:
                    found += self._lines_with(path, args.words.casefold())
                elif all(w in path.name.casefold() for w in words):
                    found.append(str(path) + ("\\" if path.is_dir() else ""))
            return ("\n".join(found[:MAX_FOUND]) or "Nothing was found.") + note
        return Plan(run, None, args.words)

    @staticmethod
    def _lines_with(path: Path, words: str) -> list[str]:
        try:
            if not path.is_file():
                return []
            text, _ = read_text(path)
        except (ToolError, OSError):
            return []
        return [f"{path}:{n}: {line.strip()[:160]}" for n, line in enumerate(text.splitlines(), 1)
                if words in line.casefold()][:5]

    def _read(self, args: ReadArgs, _turn: Turn) -> Plan:
        path = self._places.find(args.path)

        def run(_stop) -> str:
            lines = read_text(path)[0].splitlines()
            shown, size = [], 0
            for line in lines[args.start_line - 1:]:
                size += len(line) + 1
                if shown and size > READ_CHARS:
                    break
                shown.append(line[:READ_CHARS])
            last = args.start_line - 1 + len(shown)
            more = f" Continue with start_line {last + 1}." if last < len(lines) else ""
            return f"{path}, lines {args.start_line} to {last} of {len(lines)}.{more}\n" + "\n".join(shown)
        return Plan(run, None, str(path))

    # Changing

    def _create(self, args: WriteArgs, _turn: Turn) -> Plan:
        path = self._places.find(args.path, must_exist=False)
        if path.exists():
            raise ToolError(f"{path} already exists. Use edit_file to change it.")
        if len(args.content.encode()) > MAX_FILE:
            raise ToolError("That is too much text for one file.")

        def run(_stop) -> str:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8", newline="") as file:  # never replaces a file
                file.write(args.content)
            self._remember(path, None, args.content.encode())
            return f"Created {path}."
        return Plan(run, Question("Create this file?", f"{path}\n\n{args.content}", "Create"), str(path))

    def _edit(self, args: EditArgs, _turn: Turn) -> Plan:
        path = self._places.find(args.path)
        before, encoding = read_text(path)
        old, new = args.old, args.new
        if "\r\n" in before:  # the AI writes \n only
            old, new = (t.replace("\r\n", "\n").replace("\n", "\r\n") for t in (old, new))
        count = before.count(old) if old else 0
        if count != 1:
            raise ToolError("The old text was not found. Read the file again and copy it exactly."
                            if count == 0 else
                            f"The old text appears {count} times. Include more lines around it.")
        after = before.replace(old, new)
        if after == before:
            raise ToolError("That changes nothing.")
        original = path.read_bytes()

        def run(_stop) -> str:
            self._replace(path, original, after.encode(encoding))
            return f"Changed {path}."
        return Plan(run, Question("Make this change?", f"{path}\n\n{difference(before, after, path.name)}",
                                  "Change"), str(path))

    def _replace(self, path: Path, expected: bytes, new: bytes) -> None:
        if path.read_bytes() != expected:
            raise ToolError("The file changed in the meantime, so nothing was written. Read it again.")
        self._remember(path, expected, new)
        partial = path.with_name(f"{path.name}.{uuid.uuid4().hex[:6]}.tmp")
        try:
            partial.write_bytes(new)
            partial.replace(path)
        finally:
            partial.unlink(missing_ok=True)

    def _remember(self, path: Path, before: bytes | None, after: bytes) -> None:
        """Keep the old version, so the change can be undone even after a restart."""
        self._backups.mkdir(parents=True, exist_ok=True)
        name = f"{time.time_ns():020d}"
        if before is not None:
            (self._backups / f"{name}.old").write_bytes(before)
        (self._backups / f"{name}.new").write_bytes(after)
        (self._backups / f"{name}.json").write_text(
            json.dumps({"path": str(path), "created": before is None}), encoding="utf-8")
        for old in sorted(self._backups.glob("*.json"))[:-KEEP_BACKUPS]:
            self._drop(old)

    @staticmethod
    def _drop(note: Path) -> None:
        for file in (note, note.with_suffix(".old"), note.with_suffix(".new")):
            file.unlink(missing_ok=True)

    def _undo(self, _args: NoArgs, _turn: Turn) -> Plan:
        notes = sorted(self._backups.glob("*.json")) if self._backups.is_dir() else []
        if not notes:
            raise ToolError("There is no change to undo.")
        note = notes[-1]
        info = json.loads(note.read_text(encoding="utf-8"))
        path = self._places.find(info["path"])
        now, written = path.read_bytes(), note.with_suffix(".new").read_bytes()
        if now != written:
            raise ToolError(f"{path} was changed again after Sanika's edit, so it is not undone.")
        if info["created"]:
            def remove(_stop) -> str:
                self._to_bin(path)
                self._drop(note)
                return f"{path} is in the Recycle Bin."
            return Plan(remove, Question("Undo: delete the new file?", str(path), "Move to Recycle Bin"),
                        str(path))
        old = note.with_suffix(".old").read_bytes()

        def run(_stop) -> str:
            if path.read_bytes() != written:
                raise ToolError("The file changed in the meantime.")
            path.write_bytes(old)
            self._drop(note)
            return f"{path} is back to its earlier version."
        change = difference(now.decode("utf-8", "replace"), old.decode("utf-8", "replace"), path.name)
        return Plan(run, Question("Undo this change?", f"{path}\n\n{change}", "Undo"), str(path))

    # Organising

    def _new_folder(self, args: PathArgs, _turn: Turn) -> Plan:
        path = self._places.find(args.path, must_exist=False)
        if path.exists():
            raise ToolError(f"{path} already exists.")

        def run(_stop) -> str:
            path.mkdir(parents=True)
            return f"Created {path}."
        return Plan(run, Question("Create this folder?", str(path), "Create"), str(path))

    def _move(self, args: MoveArgs, _turn: Turn) -> Plan:
        source = self._places.find(args.source)
        if self._places.is_root(source):
            raise ToolError("An allowed folder itself cannot be moved.")
        target_text = args.target
        if not any(mark in target_text for mark in "\\/"):  # only a new name
            target_text = str(source.parent / target_text)
        target = self._places.find(target_text, must_exist=False)
        if target.is_dir() and target != source:
            target = target / source.name
            self._places.check(target)
        if target.exists():
            raise ToolError(f"{target} already exists. Nothing is ever overwritten.")

        def run(_stop) -> str:
            import shutil

            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                raise ToolError(f"{target} already exists.")
            shutil.move(source, target)
            return f"Moved to {target}."
        return Plan(run, Question("Move this?", f"From: {source}\nTo: {target}", "Move"),
                    f"{source} to {target}")

    def _delete(self, args: PathArgs, _turn: Turn) -> Plan:
        path = self._places.find(args.path)
        if self._places.is_root(path):
            raise ToolError("An allowed folder itself cannot be deleted.")
        detail = str(path)
        if path.is_dir():
            inside = [p for p in path.rglob("*") if p.is_file()]
            names = "\n".join(str(p.relative_to(path)) for p in inside[:30])
            detail += f"\n\nFolder with {len(inside)} files:\n{names}" + (
                "\nand more" if len(inside) > 30 else "")

        def run(_stop) -> str:
            self._to_bin(path)
            return f"{path} is in the Recycle Bin."
        return Plan(run, Question("Delete this?", detail, "Move to Recycle Bin",
                                  "It can be restored from the Recycle Bin."), str(path))

    @staticmethod
    def _to_bin(path: Path) -> None:
        file = QFile(str(path))
        if not file.moveToTrash():
            raise ToolError(f"Windows could not move it to the Recycle Bin: {file.errorString()}")

    def _open(self, args: PathArgs, _turn: Turn) -> Plan:
        import os

        path = self._places.find(args.path)
        if path.is_file() and path.suffix.casefold() not in OPENABLE:
            raise ToolError(f"Files of type '{path.suffix}' are not opened, because they may run a program.")

        def run(_stop) -> str:
            os.startfile(path)
            return f"Opened {path}."
        return Plan(run, Question("Open this?", str(path), "Open"), str(path))
