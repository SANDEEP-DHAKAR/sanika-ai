"""Voices, speed, volume and microphone permission."""

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QMessageBox, QPushButton, QSlider, QWidget,
)

from app.core.errors import SanikaError
from app.services.preferences import NATURAL_VOICES, VoicePreferences
from app.services.voices import Voice, installed_voices
from app.ui.voice_controller import VoiceController
from app.ui.widgets.basic import Card, Page, label, restyle
from app.voice.voice_files import HINDI, NATURAL, VoicePack

SPEAK = {"voice": "When I ask by voice", "always": "Always", "never": "Never"}
MIC_NOTICE = ("While the microphone is on, your speech is sent to Groq (free) or OpenAI (paid), "
              "whichever key you saved, to be turned into text. The sound is not saved on this PC. The microphone is on "
              "only after you press the button or hold F8, and it is shown in red. In a conversation it turns on again "
              "after each reply until you end it, or after 10 minutes without speech. Other voices in the room are heard too.")
SAMPLE = "Hello संदीप! मैं सानिका हूँ। बताओ, आज क्या plan है?"


class PackRow(QWidget):
    """Shows whether a voice is installed and offers to download it."""

    _progress = Signal(int)

    def __init__(self, pack: VoicePack, voices_dir: Path, voice: VoiceController) -> None:
        super().__init__()
        self._pack, self._dir, self._voice = pack, voices_dir, voice
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.status = label("")
        self.button = QPushButton(f"Download, {pack.megabytes} MB")
        self.button.setToolTip("From huggingface.co")
        self.button.clicked.connect(self._download)
        row.addWidget(self.status, 1)
        row.addWidget(self.button)
        self._progress.connect(lambda p: self.status.setText(f"Downloading, {p}%"))
        self._show()

    def _show(self) -> None:
        installed = self._pack.is_installed(self._dir)
        self.status.setText(f"{self._pack.name}, installed" if installed else "Not installed")
        restyle(self.status, "tone", "ok" if installed else "info")
        self.button.setVisible(not installed)

    def _download(self) -> None:
        self.button.setEnabled(False)
        last = [-1]

        def progress(percent: int) -> None:
            if percent != last[0]:
                last[0] = percent
                self._progress.emit(percent)

        def failed(error: Exception) -> None:
            self.button.setEnabled(True)
            self.status.setText(str(error) if isinstance(error, SanikaError)
                                else "The download failed.")
            restyle(self.status, "tone", "fail")

        self._voice.run(lambda: self._pack.download(self._dir, progress),
                        lambda _: self._show(), failed)


class VoiceSettingsScreen(Page):
    def __init__(self, ctx, tasks, voice: VoiceController) -> None:
        super().__init__("Voice settings", "How Sanika sounds and listens.")
        self._ctx, self._tasks, self._voice = ctx, tasks, voice
        self._prefs = VoicePreferences.load(ctx.db)

        speech = Card("Sanika's voice", "Works offline and costs nothing.")
        self.natural = QComboBox()
        for voice_name in NATURAL_VOICES:
            self.natural.addItem(f"Natural voice {voice_name[1:]}", voice_name)
        self.natural.addItem("Off, use the basic voices", "")
        self.natural.setCurrentIndex(self.natural.findData(self._prefs.natural_voice))
        speech.field("Natural voice for Hindi, Hinglish and English", self.natural)
        self.natural_pack = PackRow(NATURAL, ctx.voice.voices_dir, voice)
        speech.body.addWidget(self.natural_pack)
        self.voice = QComboBox()
        self.voice.addItem("Automatic female voice", "")
        speech.field("Basic voice for English and Hinglish", self.voice)
        speech.body.addWidget(label("Basic voice for Hindi script", "small"))
        self.hindi_pack = PackRow(HINDI, ctx.voice.voices_dir, voice)
        speech.body.addWidget(self.hindi_pack)

        self.speed = self._slider(speech, "Speed", 50, 200, self._prefs.speed_percent)
        self.volume = self._slider(speech, "Volume", 0, 100, self._prefs.volume_percent)
        self.speak = QComboBox()
        for value, title in SPEAK.items():
            self.speak.addItem(title, value)
        self.speak.setCurrentIndex(self.speak.findData(self._prefs.speak_replies))
        speech.field("Read replies aloud", self.speak)
        row = QHBoxLayout()
        self.result = label("", "small", wrap=True)
        self.test = QPushButton("Save and try")
        self.save = QPushButton("Save")
        self.save.setObjectName("primary")
        for button in (self.test, self.save):
            button.setEnabled(False)  # until the voice list has loaded
        self.save.clicked.connect(lambda: self._save(speak=False))
        self.test.clicked.connect(lambda: self._save(speak=True))
        row.addWidget(self.result, 1)
        row.addWidget(self.test)
        row.addWidget(self.save)
        speech.body.addLayout(row)
        self.body.addWidget(speech)

        listening = Card("Microphone", MIC_NOTICE)
        self.allow = QCheckBox("Allow Sanika to use the microphone")
        self.allow.setChecked(self._prefs.microphone_allowed)
        self.allow.toggled.connect(self._allow_changed)
        listening.body.addWidget(self.allow)
        self.continuous = QCheckBox("Keep the conversation going: listen again after each reply")
        self.continuous.setChecked(self._prefs.continuous)
        self.continuous.toggled.connect(lambda on: self._change_now(continuous=on))
        listening.body.addWidget(self.continuous)
        for title, detail in (
            ("Talk", "Click the microphone once. Your message is sent when you pause."),
            ("End the conversation", "Say \"bas\" or \"stop\", press Esc, or click the red microphone."),
            ("Push-to-talk", "Hold F8 while speaking, with this window in front."),
            ("Interrupt Sanika", "Press the microphone or F8 while she answers."),
            ("Wake word \"Hey Sanika\"", "Not available. It needs an offline listening model."),
        ):
            line = QHBoxLayout()
            line.addWidget(label(title), 1)
            line.addWidget(label(detail, "muted"))
            listening.body.addLayout(line)
        self.body.addWidget(listening)
        self.body.addStretch(1)
        voice.message.connect(self._voice_message)
        tasks.run(installed_voices, self._show_voices, lambda _: self._show_voices([]))

    @staticmethod
    def _slider(card: Card, name: str, low: int, high: int, value: int) -> QSlider:
        row = QHBoxLayout()
        number = label(f"{value}%", "small")
        row.addWidget(label(name, "small"), 1)
        row.addWidget(number)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(low, high)
        slider.setValue(value)
        slider.setPageStep(10)
        slider.setAccessibleName(name)
        slider.valueChanged.connect(lambda v: number.setText(f"{v}%"))
        card.body.addLayout(row)
        card.body.addWidget(slider)
        return slider

    def _tell(self, text: str, tone: str) -> None:
        self.result.setText(text)
        restyle(self.result, "tone", tone)

    def _voice_message(self, text: str) -> None:
        if self.isVisible() and text:
            self._tell(text, "warn")

    # Saving

    def _show_voices(self, voices: list[Voice]) -> None:
        for voice in voices:
            self.voice.addItem(voice.name + ("" if voice.female else " (male)"), voice.id)
        self.voice.setCurrentIndex(max(0, self.voice.findData(self._prefs.voice_id)))
        self.save.setEnabled(True)
        self.test.setEnabled(True)

    def _save(self, speak: bool) -> None:
        self._prefs = VoicePreferences(
            natural_voice=self.natural.currentData(),
            voice_id=self.voice.currentData(), speed_percent=self.speed.value(),
            volume_percent=self.volume.value(), speak_replies=self.speak.currentData(),
            microphone_allowed=self.allow.isChecked(), continuous=self.continuous.isChecked())
        prefs = self._prefs
        self.save.setEnabled(False)
        self.test.setEnabled(False)

        def done(_result: object) -> None:
            self._voice.reload()
            self._finish("Saved", "ok")
            if speak:
                self._voice.say(SAMPLE)

        self._tasks.run(lambda: prefs.save(self._ctx.db), done,
                        lambda _: self._finish("It could not be saved. See logs/sanika.log.", "fail"))

    def _finish(self, text: str, tone: str) -> None:
        self.save.setEnabled(True)
        self.test.setEnabled(True)
        self._tell(text, tone)

    # Microphone permission

    def _allow_changed(self, allowed: bool) -> None:
        """Takes effect at once, without touching other unsaved choices."""
        self._change_now(microphone_allowed=allowed)
        if not allowed:
            self._voice.cancel()

    def _change_now(self, **values: bool) -> None:
        self._prefs = self._prefs.model_copy(update=values)
        self._prefs.save(self._ctx.db)
        self._voice.reload()

    def ask_for_microphone(self) -> None:
        box = QMessageBox(QMessageBox.Icon.Question, "Use the microphone?", MIC_NOTICE,
                          parent=self.window())
        allow = box.addButton("Allow", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Not now", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is allow:
            self.allow.setChecked(True)
            self._voice.toggle()
        box.deleteLater()
