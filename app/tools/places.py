"""Decides which files Sanika may touch: only inside folders the user added, never secrets."""

import os
from fnmatch import fnmatch
from pathlib import Path

from app.database.local import LocalDatabase
from app.services.preferences import PermissionPreferences
from app.tools.base import ToolError

SECRET_FILES = (".env", ".env.*", "*.pem", "*.key", "*.pfx", "*.p12", "*.ppk", "*.kdbx", "*.jks",
                "id_rsa*", "id_ed25519*", "id_ecdsa*", ".npmrc", ".pypirc", ".netrc", ".git-credentials",
                "credentials*", "client_secret*", "secrets.*", "wallet.dat", "login data*", "key4.db",
                "logins.json", "*.kirbi")
NOT_SECRET = (".env.example", ".env.sample", ".env.template")
HIDDEN_FOLDERS = {".git", ".ssh", ".aws", ".azure", ".gnupg", ".kube"}
SKIP_IN_SEARCH = {"node_modules", "__pycache__", ".venv", "venv", "dist", "build", "$recycle.bin"}


def is_secret(path: Path) -> bool:
    name = path.name.casefold()
    if name in NOT_SECRET:
        return False
    return (any(fnmatch(name, pattern) for pattern in SECRET_FILES)
            or any(part.casefold() in HIDDEN_FOLDERS for part in path.parts))


def check_folder(folder: str) -> str:
    """A folder the user wants to allow. Returns it in its real form."""
    path = Path(folder).resolve()
    if not path.is_dir():
        raise ToolError("That folder does not exist.")
    if path == Path(path.anchor) or str(path).startswith("\\\\"):
        raise ToolError("Choose a folder, not a whole drive or a network place.")
    home = Path.home().resolve()
    protected = [Path(os.environ[n]).resolve() for n in
                 ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData") if os.environ.get(n)]
    protected.append(home / "AppData")
    if home.is_relative_to(path) or any(
            path.is_relative_to(p) or p.is_relative_to(path) for p in protected):
        raise ToolError("Windows, program and whole user folders are not allowed. "
                        "Choose a smaller one, such as Documents or a project.")
    if is_secret(path):
        raise ToolError("That folder holds private keys, so it is not allowed.")
    return str(path)


class Places:
    def __init__(self, db: LocalDatabase, private: tuple[Path, ...] = ()) -> None:
        """private: Sanika's own data, which no tool may touch."""
        self._db = db
        self._private = tuple(p.resolve() for p in private)

    def folders(self) -> list[Path]:
        return [Path(f) for f in PermissionPreferences.load(self._db).folders]

    def _root_of(self, path: Path) -> Path | None:
        return next((root for root in self.folders() if path.is_relative_to(root)), None)

    def find(self, text: str, must_exist: bool = True) -> Path:
        """Turn what the AI wrote into a real path that may be used."""
        text = text.strip().strip('"')
        if not text or "\0" in text or ":" in text[2:] or text.startswith(("\\\\", "//")):
            raise ToolError("That is not a usable path.")
        given = Path(text)
        roots = self.folders()
        if not roots:
            raise ToolError("No folder is allowed yet. The user can add one in the Automation screen.")
        candidates = [given] if given.is_absolute() else [
            *(root / given for root in roots),
            # "project/app.py" when the allowed folder is itself called project
            *(root.parent / given for root in roots if given.parts[:1] == (root.name,))]
        # resolve() follows links, so a link cannot lead out of an allowed folder.
        allowed = [p for p in (c.resolve() for c in candidates) if self._root_of(p)]
        if not allowed:
            raise ToolError("That is outside the allowed folders: "
                            + ", ".join(map(str, roots)))
        path = next((p for p in allowed if p.exists()), allowed[0])
        self.check(path)
        if must_exist and not path.exists():
            raise ToolError(f"{path} does not exist.")
        return path

    def check(self, path: Path) -> None:
        if any(path.is_relative_to(p) for p in self._private):
            raise ToolError("Sanika's own data cannot be used this way.")
        if is_secret(path):
            raise ToolError(f"{path.name} may hold passwords or keys, so Sanika does not touch it.")
        if path.is_reserved():
            raise ToolError("Windows does not allow that name.")

    def is_root(self, path: Path) -> bool:
        return any(root.is_relative_to(path) for root in self.folders())

    def walk(self, start: Path | None = None):
        """Every usable file and folder, without following links."""
        for root in [start] if start else self.folders():
            for folder, names, files in os.walk(root):
                here = Path(folder)
                names[:] = [n for n in sorted(names)
                            if n.casefold() not in SKIP_IN_SEARCH and self._usable(here / n)]
                for name in [*names, *sorted(files)]:
                    if self._usable(here / name):
                        yield here / name

    def _usable(self, path: Path) -> bool:
        # isjunction does not exist in Python 3.11, but a junction resolves to another place.
        return (path.resolve() == path and not is_secret(path)
                and not any(path.is_relative_to(p) for p in self._private))
