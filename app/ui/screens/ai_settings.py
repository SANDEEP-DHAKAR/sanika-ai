"""AI provider, API key and TiDB password."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLineEdit, QPushButton, QSpinBox
from pydantic import ValidationError

from app.core.errors import AIError
from app.security.secrets import CUSTOM_AI_KEY, GROQ_API_KEY, OPENAI_API_KEY, TIDB_PASSWORD
from app.services.preferences import (
    DEFAULT_MODELS, PROVIDER_URLS, AIPreferences, Provider, SyncPreferences, first_problem,
)
from app.ui.widgets.basic import Card, Page, label, restyle
from app.ui.widgets.secret_card import SecretCard

PROVIDERS = {Provider.GROQ: "Groq (free plan)", Provider.OPENAI: "OpenAI (paid)", Provider.OLLAMA: "Ollama on this PC",
             Provider.CUSTOM: "Other OpenAI-compatible service"}
LANGUAGES = {"auto": "Match my language", "hindi": "Hindi", "hinglish": "Hinglish",
             "english": "English"}
THINKING = {"none": "Quick", "low": "Light", "medium": "Balanced", "high": "Deep"}


class AISettingsScreen(Page):
    secrets_changed = Signal()
    ai_changed = Signal()

    def __init__(self, ctx, tasks) -> None:
        super().__init__("AI settings", "Choose Sanika's brain and connect your services.")
        self._ctx, self._tasks = ctx, tasks
        prefs = AIPreferences.load(ctx.db)

        brain = Card("AI brain", "Saving also checks the connection, which costs nothing.")
        self.provider = QComboBox()
        for provider, title in PROVIDERS.items():
            self.provider.addItem(title, provider)
        self.provider.setCurrentIndex(self.provider.findData(prefs.provider))
        self.url = QLineEdit(prefs.base_url)
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.model.lineEdit().setPlaceholderText("Save to load the list, or type a model name")
        self.model.setEditText(prefs.model)
        self.thinking = QComboBox()
        for value, title in THINKING.items():
            self.thinking.addItem(title, value)
        self.thinking.setCurrentIndex(self.thinking.findData(prefs.thinking))
        self.language = QComboBox()
        for value, title in LANGUAGES.items():
            self.language.addItem(title, value)
        self.language.setCurrentIndex(self.language.findData(prefs.language))
        self.context = QSpinBox()
        self.context.setRange(2, 100)
        self.context.setValue(prefs.context_messages)
        brain.field("Provider", self.provider)
        brain.field("Server address", self.url)
        brain.field("Model", self.model)
        brain.field("Thinking depth (deeper is slower and uses more, OpenAI and Groq only)", self.thinking)
        brain.field("Reply language", self.language)
        brain.field("Recent messages sent with each question (2-100)", self.context)
        row = QHBoxLayout()
        self.result = label("", "small", wrap=True)
        self.save = QPushButton("Save")
        self.save.setObjectName("primary")
        self.save.clicked.connect(self._save)
        row.addWidget(self.result, 1)
        row.addWidget(self.save)
        brain.body.addLayout(row)
        self.provider.currentIndexChanged.connect(self._provider_changed)
        self.body.addWidget(brain)

        self.groq_key = SecretCard(
            ctx, tasks, GROQ_API_KEY, "Groq API key",
            "Free: about 100 questions a day. Used for chat and for understanding your voice, "
            "which are sent to Groq.", "API key", get_url="https://console.groq.com/keys")
        self.ai_key = SecretCard(
            ctx, tasks, OPENAI_API_KEY, "OpenAI API key",
            "API usage is billed separately from a ChatGPT subscription.", "API key")
        self.custom_key = SecretCard(
            ctx, tasks, CUSTOM_AI_KEY, "Key for the other service",
            "Sent only to the server address above. Leave it empty if the server needs no key.",
            "API key")
        self.tidb = SecretCard(
            ctx, tasks, TIDB_PASSWORD, "TiDB Cloud",
            "Saving the password connects and syncs straight away. The host and username come from .env.",
            "TiDB password", after_change=ctx.reload_sync)
        self.sync_chats = QCheckBox("Also copy my chats and memories to TiDB Cloud")
        self.sync_chats.setChecked(SyncPreferences.load(ctx.db).chats)
        self.sync_chats.toggled.connect(self._save_sync)
        self.tidb.body.addWidget(self.sync_chats)
        self.tidb.body.addWidget(label(
            "Off: they stay on this PC. Turning it off later keeps the copies already in TiDB, "
            "and what you delete here is removed there only while this is on.", "small", wrap=True))
        for card in (self.groq_key, self.ai_key, self.custom_key):
            card.changed.connect(self._check)
        for card in (self.groq_key, self.ai_key, self.custom_key, self.tidb):
            card.changed.connect(self.secrets_changed)
            self.body.addWidget(card)
        self.body.addStretch(1)
        self._show_key_card()

    def _save_sync(self, on: bool) -> None:
        self._tasks.run(lambda: SyncPreferences(chats=on).save(self._ctx.db),
                        lambda _: self.secrets_changed.emit())

    def _show_key_card(self) -> None:
        self.groq_key.setVisible(self.provider.currentData() == Provider.GROQ)
        self.ai_key.setVisible(self.provider.currentData() == Provider.OPENAI)
        self.custom_key.setVisible(self.provider.currentData() == Provider.CUSTOM)

    def _provider_changed(self) -> None:
        provider = Provider(self.provider.currentData())
        self.url.setText(PROVIDER_URLS[provider])
        self.model.clear()
        self.model.setEditText(DEFAULT_MODELS[provider])
        self._show_key_card()

    def _tell(self, text: str, tone: str) -> None:
        self.result.setText(text)
        restyle(self.result, "tone", tone)

    def _save(self) -> None:
        try:
            prefs = AIPreferences(
                provider=self.provider.currentData(), base_url=self.url.text(),
                model=self.model.currentText(), thinking=self.thinking.currentData(),
                language=self.language.currentData(),
                context_messages=self.context.value())
        except ValidationError as exc:
            self._tell(first_problem(exc), "fail")
            return
        self.save.setEnabled(False)
        self._tasks.run(lambda: prefs.save(self._ctx.db),
                        self._saved, lambda _: self._finish(
                            "It could not be saved. See logs/sanika.log.", "fail"))

    def _finish(self, text: str, tone: str) -> None:
        self.save.setEnabled(True)
        self._tell(text, tone)

    def _saved(self, _result: object) -> None:
        self.ai_changed.emit()
        self._check()

    def _check(self) -> None:
        """Use the saved settings to fetch the model list."""
        self.save.setEnabled(False)
        self._tell("Checking the connection", "info")
        self._tasks.run(
            lambda: (AIPreferences.load(self._ctx.db).model, self._ctx.ai.list_models()),
            self._connected,
            lambda error: self._finish(
                f"Saved, but not connected. {error}" if isinstance(error, AIError)
                else "Saved, but the connection check did not finish.", "warn"))

    def _connected(self, result: tuple[str, list[str]]) -> None:
        model, models = result
        typed = self.model.currentText()
        self.model.clear()
        self.model.addItems(models)
        self.model.setEditText(typed)
        if not model:
            self._finish("Connected. Now choose a model and save.", "warn")
        elif model in models or f"{model}:latest" in models:  # Ollama adds ":latest"
            self._finish("Saved and connected", "ok")
        else:
            self._finish(f"Connected, but '{model}' is not in the list of models.", "warn")
