"""Voice from button press to spoken reply, with fake devices and a fake AI."""

import threading

import numpy as np
import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.ai.service import SPEECH_URLS
from app.core.assistant_state import AssistantState as State
from app.core.conversation import Role
from app.core.errors import VoiceError
from app.security.secrets import GROQ_API_KEY
from app.services.preferences import Provider, VoicePreferences
from app.ui.main_window import MainWindow
from app.voice.audio import Audio
from app.voice.synthesizer import Synthesizer
from tests.fake_audio import FakeMicrophone, FakeOutput, quiet
from tests.helpers import wait_until


@pytest.fixture
def spoken(monkeypatch):
    said = []

    def speak(_self, text, voice_id="", speed=1.0, natural_voice=""):
        said.append(text)
        return Audio(np.ones(1600, np.int16), 16_000)
    monkeypatch.setattr(Synthesizer, "speak", speak)
    FakeOutput.played.clear()
    return said


@pytest.fixture
def window(qt, ctx, online, spoken, monkeypatch):
    monkeypatch.setitem(SPEECH_URLS, Provider.GROQ, online.url)
    ctx.secrets.set(GROQ_API_KEY, "k")
    VoicePreferences(microphone_allowed=True, continuous=False).save(ctx.db)
    w = MainWindow(ctx)
    w.resize(1320, 800)
    w.show()
    wait_until(lambda: w.chat.state is State.IDLE and not w._syncing)
    yield w
    w.close()
    w.deleteLater()
    assert FakeMicrophone.open_now == 0


def composer(window):
    return window.dashboard.chat_panel.composer


def hint(window):
    return window.dashboard.chat_panel.hint.text()


def settled(window):
    wait_until(lambda: window.voice._request is None and not window.chat.busy
               and not window.voice.speaking)


def test_talk_and_hear_the_answer(window, online, spoken):
    states = []
    window.chat.state_changed.connect(states.append)
    composer(window).mic.click()
    assert window.sidebar.mic_on.isVisible() and composer(window).mic.property("recording")
    settled(window)
    assert not window.sidebar.mic_on.isVisible() and not composer(window).mic.property("recording")
    assert [m.role for m in window.chat.messages] == [Role.USER, Role.ASSISTANT]
    assert window.chat.messages[0].text == "नमस्ते सानिका"
    assert spoken == ["Namaste Sandeep!", "कैसे हैं?"] and FakeOutput.played
    assert "read aloud" in online.requests[0]["messages"][0]["content"]
    order = [s for i, s in enumerate(states) if s in (State.LISTENING, State.SPEAKING) and s not in states[:i]]
    assert order == [State.LISTENING, State.SPEAKING] and window.chat.state is State.IDLE


def test_typed_question_is_silent_unless_always(window, ctx, spoken):
    window.chat.send("hi")
    settled(window)
    assert spoken == []
    VoicePreferences(speak_replies="always").save(ctx.db)
    window.voice.reload()
    window.chat.send("hi")
    settled(window)
    assert len(spoken) == 2


def test_no_recording_without_permission(window, ctx, monkeypatch):
    VoicePreferences().save(ctx.db)
    window.voice.reload()
    asked = []
    window.voice.consent_needed.disconnect()
    window.voice.consent_needed.connect(lambda: asked.append(1))
    monkeypatch.setattr(FakeMicrophone, "error", AssertionError("microphone opened"))
    composer(window).mic.click()
    assert asked == [1] and not window.voice.recording


def test_without_a_key_the_microphone_stays_off(window, ctx):
    ctx.secrets.delete(GROQ_API_KEY)
    composer(window).mic.click()
    assert not window.voice.recording and "Groq API key" in hint(window)


def test_nothing_said(window, online, monkeypatch):
    monkeypatch.setattr(FakeMicrophone, "sound", quiet(9000))
    composer(window).mic.click()
    settled(window)
    assert "did not hear" in hint(window) and online.uploads == [] and window.chat.messages == []


def test_escape_cancels_recording(window, online, monkeypatch):
    monkeypatch.setattr(FakeMicrophone, "delay", 0.01)
    composer(window).mic.click()
    QTest.qWait(50)
    window.voice.cancel()
    assert not window.voice.recording and window.chat.state is State.IDLE
    wait_until(lambda: FakeMicrophone.open_now == 0)
    QTest.qWait(100)
    assert online.uploads == [] and window.chat.messages == []


def test_problems_are_shown(window, online, monkeypatch):
    online.heard = "busy"
    composer(window).mic.click()
    settled(window)
    assert "free limit" in hint(window)
    monkeypatch.setattr(FakeMicrophone, "error", VoiceError("No microphone could be opened."))
    composer(window).mic.click()
    settled(window)
    assert "No microphone" in hint(window) and composer(window).mic.isEnabled()


def test_microphone_interrupts_sanika(window, monkeypatch):
    monkeypatch.setattr(FakeOutput, "block", threading.Event())
    monkeypatch.setattr(FakeMicrophone, "delay", 0.01)
    monkeypatch.setattr(Synthesizer, "speak",
                        lambda *a, **k: Audio(np.ones(16_000 * 20, np.int16), 16_000))
    window.voice.say("Ek lambi baat.")
    wait_until(lambda: FakeOutput.played)
    assert composer(window).send.toolTip() == "Stop"
    composer(window).mic.click()
    assert not window.voice.speaking and window.voice.recording
    window.voice.cancel()


def test_stop_button_silences_a_running_reply(window, ctx, monkeypatch):
    VoicePreferences(speak_replies="always").save(ctx.db)
    window.voice.reload()
    window.chat.send("slow")
    wait_until(lambda: "word" in window.chat.messages[-1].text)
    composer(window).send.click()
    assert not window.voice.speaking and not window.chat.busy


def test_push_to_talk(window, online, monkeypatch):
    monkeypatch.setattr(FakeMicrophone, "delay", 0.004)
    box = composer(window).input
    QTest.keyPress(box, Qt.Key.Key_F8)
    assert window.voice.holding
    wait_until(lambda: FakeMicrophone.reads > 85)  # speech and a pause of over a second
    assert window.voice.recording  # the pause does not end it
    QTest.keyRelease(box, Qt.Key.Key_F8)
    settled(window)
    assert len(online.uploads) == 1 and box.toPlainText() == ""


def test_losing_focus_ends_push_to_talk(window, monkeypatch):
    monkeypatch.setattr(FakeMicrophone, "delay", 0.004)
    window.voice.start(hold=True)
    monkeypatch.setattr(window, "isActiveWindow", lambda: False)
    QApplication.sendEvent(window, QEvent(QEvent.Type.ActivationChange))
    wait_until(lambda: not window.voice.recording)
    window.voice.cancel()


def test_closing_while_listening(window, monkeypatch):
    monkeypatch.setattr(FakeMicrophone, "delay", 0.01)
    composer(window).mic.click()
    window.close()
    assert FakeMicrophone.open_now == 0


def test_settings_save_and_try(window, ctx, spoken):
    page = window.voice_settings
    page.speed.setValue(150)
    page.speak.setCurrentIndex(page.speak.findData("never"))
    page.test.click()
    wait_until(lambda: len(spoken) == 3)
    assert VoicePreferences.load(ctx.db).natural_voice == "F3"
    saved = VoicePreferences.load(ctx.db)
    assert (saved.speed_percent, saved.speak_replies, saved.microphone_allowed) == (150, "never", True)
    page.allow.setChecked(False)
    assert not VoicePreferences.load(ctx.db).microphone_allowed


# A conversation that goes on until the user ends it

@pytest.fixture
def talk(window, ctx, monkeypatch):
    """The microphone hears one sentence each time it is opened, for the given number of times."""
    VoicePreferences(microphone_allowed=True).save(ctx.db)
    window.voice.reload()
    monkeypatch.setattr("app.ui.voice_controller.AFTER_SPEECH_MS", 5)
    heard = FakeMicrophone.sound

    class Talk:
        opened = 0
        sentences = 1

    def open_microphone(_self):
        Talk.opened += 1
        more = Talk.opened <= Talk.sentences
        FakeMicrophone.sound = heard if more else quiet(100)
        FakeMicrophone.delay = 0 if more else 0.005
        return FakeMicrophone()
    monkeypatch.setattr("app.voice.service.VoiceService.open_microphone", open_microphone)
    yield Talk
    window.voice.cancel()
    wait_until(lambda: FakeMicrophone.open_now == 0)
    FakeMicrophone.sound, FakeMicrophone.delay = heard, 0.0


def listening_after(window, talk, times):
    wait_until(lambda: talk.opened == times and window.voice.recording, 20_000)


def test_conversation_goes_on_by_itself(window, online, talk):
    talk.sentences = 12
    composer(window).mic.click()
    listening_after(window, talk, 13)
    assert [m.role for m in window.chat.messages] == [Role.USER, Role.ASSISTANT] * 12
    assert len(window.chat.conversations.items) == 1 and window.voice.conversation
    assert window.sidebar.mic_on.isVisible() and window.dashboard.chat_panel.conversation.isVisible()
    assert len(online.requests[-1]["messages"]) > 10  # it remembers what was said before
    composer(window).mic.click()  # the red button ends it
    assert not window.voice.conversation and not window.voice.recording
    QTest.qWait(100)
    assert talk.opened == 13


def test_sanika_never_listens_to_herself(window, talk, monkeypatch):
    talk.sentences = 3
    together = []
    write = FakeOutput.write
    monkeypatch.setattr(FakeOutput, "write", lambda self, s: (together.append(FakeMicrophone.open_now), write(self, s)))
    composer(window).mic.click()
    listening_after(window, talk, 4)
    assert together and set(together) == {0}


@pytest.mark.parametrize("words", ["बस।", "Stop.", "सानिका, बंद करो", "Bye bye!"])
def test_words_that_end_it(window, online, talk, spoken, words):
    online.heard = words
    composer(window).mic.click()
    wait_until(lambda: not window.voice.conversation)
    settled(window)
    assert window.chat.messages == [] and online.requests == [] and spoken == ["ठीक है।"] and talk.opened == 1


def test_requests_that_only_contain_such_words():
    from app.ui.voice_controller import wants_to_end
    assert not any(map(wants_to_end, ["VS Code band karo", "बस का टाइम बताओ", "stop watch kholo", "", "सानिका"]))


def test_problems_do_not_end_it(window, online, talk, spoken, monkeypatch):
    talk.sentences = 3
    original = window._ctx.voice.understand
    results = [VoiceError("No internet"), None, None]

    def understand(sound):
        problem = results.pop(0)
        if problem:
            raise problem
        return original(sound)
    monkeypatch.setattr(window._ctx.voice, "understand", understand)
    online.script = ["bad tool call", "bad tool call", "Works again."]  # the first reply fails
    composer(window).mic.click()
    listening_after(window, talk, 4)
    assert any("माफ़ करना" in s for s in spoken) and window.voice.conversation
    assert window.chat.messages[-1].text == "Works again."


def test_a_lasting_problem_ends_it(window, online, talk, monkeypatch):
    monkeypatch.setattr("app.ui.voice_controller.MAX_FAILURES", 2)
    talk.sentences = 99
    online.heard = "bad key"
    composer(window).mic.click()
    wait_until(lambda: not window.voice.conversation)
    assert "conversation was ended" in hint(window) and len(online.uploads) == 2


def test_noise_and_unclear_words_are_ignored(window, online, talk):
    talk.sentences = 4
    online.heard = " "
    composer(window).mic.click()
    listening_after(window, talk, 5)
    assert window.chat.messages == [] and window.voice.conversation


def test_long_silence_turns_the_microphone_off(window, talk, monkeypatch):
    monkeypatch.setattr("app.ui.voice_controller.IDLE_SECONDS", 0.5)
    talk.sentences = 0
    composer(window).mic.click()
    wait_until(lambda: not window.voice.conversation)
    assert "Nobody spoke" in hint(window) and not window.voice.recording


def test_interrupting_keeps_the_conversation(window, talk, monkeypatch):
    monkeypatch.setattr(FakeOutput, "block", threading.Event())
    monkeypatch.setattr(Synthesizer, "speak", lambda *a, **k: Audio(np.ones(16_000 * 20, np.int16), 16_000))
    composer(window).mic.click()
    wait_until(lambda: window.voice.speaking and FakeOutput.played)
    composer(window).mic.click()
    assert window.voice.recording and window.voice.conversation and not window.voice.speaking


@pytest.mark.parametrize("how", ["stop", "escape", "button"])
def test_every_way_to_stop_while_she_speaks(window, talk, monkeypatch, how):
    monkeypatch.setattr(FakeOutput, "block", threading.Event())
    monkeypatch.setattr(Synthesizer, "speak", lambda *a, **k: Audio(np.ones(16_000 * 20, np.int16), 16_000))
    composer(window).mic.click()
    wait_until(lambda: window.voice.speaking and FakeOutput.played)
    {"stop": composer(window).send.click, "escape": window.voice.cancel,
     "button": window.dashboard.chat_panel.end.click}[how]()
    QTest.qWait(100)
    assert not (window.voice.conversation or window.voice.speaking or window.voice.recording or window.chat.busy)
    assert talk.opened == 1 and not window.dashboard.chat_panel.conversation.isVisible()


def test_typing_during_a_conversation(window, talk, spoken):
    talk.sentences = 0
    composer(window).mic.click()
    listening_after(window, talk, 1)
    window.chat.send("typed")
    assert not window.voice.recording
    listening_after(window, talk, 2)
    assert spoken and window.voice.conversation


def test_it_goes_on_when_replies_are_not_read_aloud(window, ctx, talk, spoken):
    VoicePreferences(microphone_allowed=True, speak_replies="never").save(ctx.db)
    window.voice.reload()
    talk.sentences = 2
    composer(window).mic.click()
    listening_after(window, talk, 3)
    assert spoken == [] and len(window.chat.messages) == 4


def test_second_free_speech_model_helps_out(ctx, window, online, monkeypatch):
    from app.ai import client
    seen = []
    real = client.AIClient._whisper_once

    async def once(self, model, *a, **k):
        seen.append(model)
        if model == "whisper-large-v3":
            online.heard = "busy"
        else:
            online.heard = "ठीक"
        return await real(self, model, *a, **k)
    monkeypatch.setattr(client.AIClient, "_whisper_once", once)
    assert ctx.ai.transcribe(b"RIFF") == "ठीक" and seen == ["whisper-large-v3", "whisper-large-v3-turbo"]


def test_trying_the_voice_during_a_conversation(window, talk, spoken):
    talk.sentences = 0
    composer(window).mic.click()
    listening_after(window, talk, 1)
    window.voice.say("Ek namoona.")
    assert not window.voice.recording
    listening_after(window, talk, 2)
    assert spoken == ["Ek namoona."]
