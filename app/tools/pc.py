"""Apps, websites, email drafts, screenshots and the state of this PC."""

import json
import os
import subprocess
import threading
import webbrowser
from collections.abc import Callable
from datetime import datetime
from difflib import get_close_matches
from pathlib import Path
from urllib.parse import quote, urlsplit

import psutil
from pydantic import Field

from app.database.local import LocalDatabase
from app.services.preferences import PermissionPreferences
from app.tools.base import Args, Plan, Question, Tool, ToolError, Turn

GB = 1024**3
NICKNAMES = {"vs code": "visual studio code", "vscode": "visual studio code", "chrome": "google chrome",
             "edge": "microsoft edge", "browser": "microsoft edge", "calc": "calculator",
             "explorer": "file explorer", "files": "file explorer"}
LIST_APPS = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
             "ConvertTo-Json -Compress @(Get-StartApps | Select-Object Name,AppID)")


class AppArgs(Args):
    name: str


class SiteArgs(Args):
    url: str = Field(description="Full https address")


class EmailArgs(Args):
    to: str = ""
    subject: str
    body: str


class NoArgs(Args):
    pass


def check_url(url: str) -> str:
    """Returns the site name. Only ordinary web addresses pass."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
        _ = parts.port
    except ValueError:
        host, parts = None, None
    if not host or parts.scheme not in ("http", "https") or parts.username or parts.password or any(
            c.isspace() or ord(c) < 32 for c in url):
        raise ToolError("Only full web addresses that start with https:// can be opened.")
    return host.casefold().removeprefix("www.")


class PcTools:
    def __init__(self, db: LocalDatabase, pictures: Path) -> None:
        self._db, self._pictures = db, pictures
        self._apps: dict[str, str] = {}
        self._apps_lock = threading.Lock()
        # Set by the window, because only the UI thread may read the screen.
        self.grab_screen: Callable[[Path], bool] | None = None

    def tools(self) -> list[Tool]:
        found = [
            Tool("open_app", "Open an installed app by name.", AppArgs, self._open_app, "Opening the app"),
            Tool("open_website", "Open a page in the user's browser, also for YouTube or Google searches.",
                 SiteArgs, self._open_site, "Opening the page"),
            Tool("draft_email", "Open a prepared email in the user's mail app. The user sends it.",
                 EmailArgs, self._email, "Preparing the email"),
            Tool("pc_status", "Battery, memory, processor and disk of this PC.", NoArgs, self._status,
                 "Checking the PC"),
        ]
        if self.grab_screen:
            found.append(Tool("take_screenshot", "Save a picture of the screen. You cannot see it.",
                              NoArgs, self._screenshot, "Taking a screenshot"))
        return found

    # Apps

    def apps(self) -> dict[str, str]:
        """Name: identifier, as in the Start menu."""
        with self._apps_lock:
            if not self._apps:
                try:
                    result = subprocess.run(
                        ["powershell", "-NoProfile", "-NonInteractive", "-Command", LIST_APPS],
                        capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
                    self._apps = {a["Name"]: a["AppID"]
                                  for a in json.loads(result.stdout.decode("utf-8", "replace"))}
                except (OSError, ValueError, subprocess.TimeoutExpired):
                    raise ToolError("The list of installed apps could not be read.") from None
            return self._apps

    def _match(self, wanted: str) -> str:
        names = {name.casefold(): name for name in self.apps()}
        wanted = " ".join(wanted.casefold().split())
        wanted = wanted if wanted in names else NICKNAMES.get(wanted, wanted)
        if wanted in names:
            return names[wanted]
        partly = [n for n in names if wanted and wanted in n and "uninstall" not in n]
        if len(partly) == 1:
            return names[partly[0]]
        near = partly or get_close_matches(wanted, names, n=5, cutoff=0.6)
        raise ToolError("That app was not found." + (
            " Similar: " + ", ".join(names[n] for n in near[:8]) if near else ""))

    def _open_app(self, args: AppArgs, _turn: Turn) -> Plan:
        name = self._match(args.name)
        permissions = PermissionPreferences.load(self._db)

        def run(_stop) -> str:
            subprocess.Popen([os.path.join(os.environ["SystemRoot"], "explorer.exe"),
                              f"shell:AppsFolder\\{self.apps()[name]}"])
            return f"Windows was asked to open {name}."
        return Plan(run, Question("Open this app?", name, "Open", always=f"Always open {name}"), name,
                    allowed=name in permissions.apps, allow_always=lambda: self._allow("apps", name))

    def _allow(self, kind: str, value: str) -> None:
        permissions = PermissionPreferences.load(self._db)
        known = getattr(permissions, kind)
        if value not in known:
            permissions.change(self._db, **{kind: (*known, value)})

    # Web and email

    def _open_site(self, args: SiteArgs, _turn: Turn) -> Plan:
        url = args.url.strip()
        site = check_url(url)

        def run(_stop) -> str:
            if not webbrowser.open(url):
                raise ToolError("Windows could not open the browser.")
            return f"Opened {url} in the browser."
        return Plan(run, Question("Open this page?", url, "Open", always=f"Always open {site}"), url,
                    allowed=site in PermissionPreferences.load(self._db).sites,
                    allow_always=lambda: self._allow("sites", site))

    def _email(self, args: EmailArgs, _turn: Turn) -> Plan:
        if any(c in args.to for c in "?&\r\n"):
            raise ToolError("That is not a usable email address.")
        link = f"mailto:{quote(args.to, safe='@,.+-_')}?subject={quote(args.subject)}&body={quote(args.body)}"
        if len(link) > 1900:
            raise ToolError("The text is too long for a prepared email. Make it shorter.")

        def run(_stop) -> str:
            os.startfile(link)
            return "The prepared email was opened in the mail app. It has not been sent."
        return Plan(run, Question("Open this email in your mail app?",
                                  f"To: {args.to or 'empty'}\nSubject: {args.subject}\n\n{args.body}",
                                  "Open", "Nothing is sent until you press Send in the mail app."),
                    "email draft")

    # This PC

    def _status(self, _args: NoArgs, _turn: Turn) -> Plan:
        def run(_stop) -> str:
            memory = psutil.virtual_memory()
            lines = [f"Processor: {psutil.cpu_percent(0.5):.0f}% busy",
                     f"Memory: {memory.available / GB:.1f} GB free of {memory.total / GB:.1f} GB"]
            if battery := psutil.sensors_battery():
                lines.append(f"Battery: {battery.percent:.0f}%, "
                             + ("plugged in" if battery.power_plugged else "on battery"))
            for disk in psutil.disk_partitions():
                try:
                    usage = psutil.disk_usage(disk.mountpoint)
                except OSError:
                    continue
                lines.append(f"Disk {disk.mountpoint} {usage.free / GB:.0f} GB free of {usage.total / GB:.0f} GB")
            busiest = sorted(psutil.process_iter(["name", "memory_info"]), reverse=True,
                             key=lambda p: p.info["memory_info"].rss if p.info["memory_info"] else 0)[:5]
            lines.append("Most memory: " + ", ".join(
                f"{p.info['name']} {p.info['memory_info'].rss / 1024**2:.0f} MB"
                for p in busiest if p.info["memory_info"]))
            return "\n".join(lines)
        return Plan(run, None)

    def _screenshot(self, _args: NoArgs, _turn: Turn) -> Plan:
        file = self._pictures / f"Screenshot {datetime.now():%Y-%m-%d %H-%M-%S}.png"

        def run(_stop) -> str:
            self._pictures.mkdir(parents=True, exist_ok=True)
            if not self.grab_screen(file):
                raise ToolError("The screenshot could not be saved.")
            return f"Saved as {file}."
        return Plan(run, Question("Take a screenshot?", f"The whole main screen is saved as\n{file}",
                                  "Take it", "The picture stays on this PC."), str(file))
