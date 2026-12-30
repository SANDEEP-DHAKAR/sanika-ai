"""What Sanika may do on this PC and on the web."""

from PySide6.QtWidgets import QCheckBox, QFileDialog, QHBoxLayout, QPushButton, QVBoxLayout

from app.core.errors import SanikaError
from app.security.secrets import TAVILY_API_KEY
from app.services.preferences import PermissionPreferences
from app.tools.places import check_folder
from app.ui.widgets.basic import Card, Page, label, restyle
from app.ui.widgets.secret_card import SecretCard

RULES = (
    "Sanika shows the exact change, command, address or file and waits for you before she creates, edits, "
    "moves, deletes, runs or opens anything.",
    "Deleted files go to the Recycle Bin. Files are never overwritten by a move, and her last edits "
    "can be undone: say \"undo\".",
    "She never opens files that usually hold passwords or keys, such as .env.",
    "She cannot send messages or emails. She prepares an email and you press Send.",
)


class AutomationScreen(Page):
    def __init__(self, ctx, tasks) -> None:
        super().__init__("Automation", "What Sanika may do on this PC. Everything she does is listed in Activity.")
        self._ctx, self._tasks = ctx, tasks
        prefs = PermissionPreferences.load(ctx.db)

        main = Card("Permissions")
        self.actions = QCheckBox("Let Sanika act on this PC. She asks before each action.")
        self.actions.setChecked(prefs.actions)
        self.web = QCheckBox("Let Sanika look things up on the web")
        self.web.setChecked(prefs.web)
        self.actions.toggled.connect(lambda on: self._change(actions=on))
        self.web.toggled.connect(lambda on: self._change(web=on))
        main.body.addWidget(self.actions)
        main.body.addWidget(self.web)
        for rule in RULES:
            main.body.addWidget(label("•  " + rule, "muted", wrap=True))
        self.body.addWidget(main)

        folders = Card("Allowed folders",
                       "She can use files, change code and run commands only inside these. What she reads "
                       "there is sent to the AI service you chose.")
        self.folders = QVBoxLayout()
        folders.body.addLayout(self.folders)
        row = QHBoxLayout()
        self.result = label("", "small", wrap=True)
        self.add = QPushButton("Add a folder")
        self.add.setObjectName("primary")
        self.add.clicked.connect(self._choose_folder)
        row.addWidget(self.result, 1)
        row.addWidget(self.add)
        folders.body.addLayout(row)
        self.body.addWidget(folders)

        always = Card("Opened without asking",
                      "Filled when you press \"Always open\" in a question. After she has read a page or "
                      "file, she asks for these too.")
        self.always = QVBoxLayout()
        always.body.addLayout(self.always)
        self.body.addWidget(always)

        self.search_key = SecretCard(
            ctx, tasks, TAVILY_API_KEY, "Web search",
            "Without a key she can look up short facts, weather and pages you name. A free Tavily key adds full web "
            "and news search: 1,000 searches a month, no card. Your search words are then sent to Tavily.",
            "Tavily API key", get_url="https://app.tavily.com")
        self.body.addWidget(self.search_key)
        self.body.addStretch(1)
        self._draw(prefs)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._tasks.run(lambda: PermissionPreferences.load(self._ctx.db), self._draw)

    def _change(self, **values: object) -> None:
        self._tasks.run(
            lambda: PermissionPreferences.load(self._ctx.db).change(self._ctx.db, **values), self._draw,
            self._failed)

    def _failed(self, error: Exception) -> None:
        self.result.setText(str(error) if isinstance(error, SanikaError)
                            else "It could not be saved. See logs/sanika.log.")
        restyle(self.result, "tone", "fail")

    def _choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder Sanika may use")
        if folder:
            self.add_folder(folder)

    def add_folder(self, folder: str) -> None:
        self.result.setText("")

        def work() -> PermissionPreferences:
            path = check_folder(folder)
            prefs = PermissionPreferences.load(self._ctx.db)
            return prefs if path in prefs.folders else prefs.change(
                self._ctx.db, folders=(*prefs.folders, path))
        self._tasks.run(work, self._draw, self._failed)

    def _remove(self, kind: str, value: str) -> None:
        def work() -> PermissionPreferences:
            prefs = PermissionPreferences.load(self._ctx.db)
            return prefs.change(self._ctx.db, **{
                kind: tuple(v for v in getattr(prefs, kind) if v != value)})
        self._tasks.run(work, self._draw, self._failed)

    def _draw(self, prefs: PermissionPreferences) -> None:
        self._fill(self.folders, [("folders", f) for f in prefs.folders],
                   "No folder yet. Add one, for example a project you are working on.")
        self._fill(self.always, [("apps", a) for a in prefs.apps] + [("sites", s) for s in prefs.sites],
                   "Nothing. Every app and site is asked first.")

    def _fill(self, layout: QVBoxLayout, items: list[tuple[str, str]], empty: str) -> None:
        while layout.count():
            widget = layout.takeAt(0).widget()
            if widget:
                widget.hide()
                widget.deleteLater()
        for kind, value in items:
            card = Card()
            card.body.setContentsMargins(14, 7, 10, 7)
            row = QHBoxLayout()
            row.addWidget(label(value, wrap=True), 1)
            remove = QPushButton("Remove")
            remove.setAccessibleName(f"Remove {value}")
            remove.clicked.connect(lambda _=False, k=kind, v=value: self._remove(k, v))
            row.addWidget(remove)
            card.body.addLayout(row)
            layout.addWidget(card)
        if not items:
            layout.addWidget(label(empty, "muted", wrap=True))
