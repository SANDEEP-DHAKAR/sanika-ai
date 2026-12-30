import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit

from app.core.assistant_state import AssistantState
from app.core.conversation import MAX_MESSAGE_CHARS, ConversationList, Role
from app.security.secrets import OPENAI_API_KEY, TIDB_PASSWORD
from app.services.preferences import AIPreferences, Provider, VoicePreferences
from app.ui.main_window import MainWindow
from app.ui.screens.dashboard import greeting
from tests.helpers import wait_until


@pytest.fixture
def window(qt, ctx):
    w = MainWindow(ctx)
    w.resize(1320, 800)
    w.show()
    wait_until(lambda: w.dashboard.system.refresh_button.isEnabled() and not w._syncing)
    yield w
    w.close()
    w.deleteLater()


# Conversations

def test_conversation_titles_and_new_chat():
    chats = ConversationList()
    first = chats.current
    assert chats.new() is first  # still empty, so it is reused
    first.add(Role.USER, "नमस्ते " * 20)
    assert len(first.title) <= 40 and first.title.endswith("…")
    second = chats.new()
    assert second is not first and chats.new() is second
    chats.current = first
    assert chats.new() is second
    assert len(chats.items) == 2


# Preferences

def test_preferences_survive_and_bad_data_is_ignored(ctx):
    AIPreferences(provider=Provider.OLLAMA, base_url="http://localhost:11434/v1/", model="m").save(ctx.db)
    loaded = AIPreferences.load(ctx.db)
    assert (loaded.provider, loaded.base_url) == (Provider.OLLAMA, "http://localhost:11434/v1")
    ctx.db.set_setting(VoicePreferences.key(), {"speed_percent": 9999})
    assert VoicePreferences.load(ctx.db) == VoicePreferences()


@pytest.mark.parametrize("url", [
    "", "api.example.com", "http://example.com/v1", "ftp://x.com", "https://user:pw@x.com",
    "http://localhost.evil.com", "https://x.com:notaport", "https://[bad",
])
def test_unsafe_server_addresses_are_refused(url):
    with pytest.raises(ValueError):
        AIPreferences(provider=Provider.CUSTOM, base_url=url)


# Window

def test_every_screen_opens(window):
    for index, button in enumerate(window.sidebar.buttons):
        button.click()
        assert window.stack.currentIndex() == index
        assert button.isChecked()


def test_dashboard_shows_real_status(window):
    assert window.dashboard.system.services["Database"].text() == "Ready"
    assert window.dashboard.system.services["TiDB Cloud"].text() == "Not set up"
    assert "not connected" in window.dashboard.status.text()


def test_typing_and_enter_sends_on_both_screens(window):
    box = window.dashboard.chat_panel.composer.input
    QTest.keyClicks(box, "hello")
    QTest.keyClick(box, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    QTest.keyClicks(box, "sanika")
    QTest.keyClick(box, Qt.Key.Key_Return)
    assert box.toPlainText() == ""
    wait_until(lambda: not window.chat.busy)
    assert "Add your free Groq API key" in window.chat.messages[-1].text
    assert [m.role for m in window.chat.messages] == [Role.USER, Role.NOTICE]
    assert window.chat.messages[0].text == "hello\nsanika"
    assert len(window.dashboard.chat_panel.view.bubbles) == 2
    window.go_to(1)
    assert len(window.chat_screen.panel.view.bubbles) == 2


def test_empty_or_too_long_text_is_not_sent(window):
    composer = window.dashboard.chat_panel.composer
    for text in ("  \n ", "x" * (MAX_MESSAGE_CHARS + 1)):
        composer.input.setPlainText(text)
        assert not composer.send.isEnabled()
        QTest.keyClick(composer.input, Qt.Key.Key_Return)
    assert window.chat.messages == []


def test_html_is_shown_as_text(window):
    window.chat.send("<b>hi</b>")
    text = window.dashboard.chat_panel.view.bubbles[0].text
    assert text.textFormat() is Qt.TextFormat.PlainText and text.text() == "<b>hi</b>"


def test_bubble_height_follows_width(window):
    window.chat.send("word " * 120)
    text = window.dashboard.chat_panel.view.bubbles[0].text
    window.resize(860, 600)
    window.resize(1320, 800)
    metrics = text.fontMetrics()
    needed = metrics.boundingRect(0, 0, text.width(), 10_000, Qt.TextFlag.TextWordWrap, text.text())
    assert 0 <= text.height() - needed.height() <= metrics.lineSpacing()


def test_switching_conversations(window):
    window.chat.send("first")
    wait_until(lambda: not window.chat.busy)
    first = window.chat.conversations.current.id
    window.chat.new()
    assert window.dashboard.chat_panel.view.bubbles == []
    window.chat.select(first)
    assert window.dashboard.chat_panel.view.bubbles[0].message.text == "first"


def test_ai_settings_save(window, ctx):
    page = window.ai_settings
    page.provider.setCurrentIndex(page.provider.findData(Provider.OLLAMA))
    assert "11434" in page.url.text()
    page.model.setEditText("some-model")
    page.save.click()
    wait_until(lambda: page.result.text().startswith("Saved, but not connected. Ollama"))
    assert AIPreferences.load(ctx.db).model == "some-model"
    page.url.setText("http://example.com")
    page.save.click()
    assert "https" in page.result.text()
    page.provider.setCurrentIndex(page.provider.findData(Provider.OPENAI))
    page.url.setText("https://example.com/v1")
    page.save.click()
    assert "Other OpenAI-compatible" in page.result.text()


def test_secret_is_saved_hidden_and_removable(window, ctx):
    card = window.ai_settings.ai_key
    assert not window.ai_settings.groq_key.isHidden() and card.isHidden()  # the free one is the default
    assert card.input.echoMode() is QLineEdit.EchoMode.Password
    card.input.setText("test-value-123")
    card.save.click()
    wait_until(lambda: card.remove.isEnabled())
    assert card.input.text() == ""
    assert ctx.secrets.get(OPENAI_API_KEY).get_secret_value() == "test-value-123"
    assert "test-value-123" not in str([(a.action, a.detail) for a in ctx.db.recent_actions()])
    card.remove.click()
    wait_until(lambda: card.result.text() == "Not set")
    assert ctx.secrets.get(OPENAI_API_KEY) is None


def test_saving_tidb_password_reloads_sync(window, ctx, monkeypatch):
    calls = []
    window.ai_settings.tidb._after = lambda: calls.append(ctx.secrets.get(TIDB_PASSWORD) is not None)
    window.ai_settings.tidb.input.setText("pw")
    window.ai_settings.tidb.save.click()
    wait_until(lambda: calls)
    assert calls == [True]


def test_activity_lists_and_filters(window, ctx):
    ctx.db.log_action("file.open", "ok", "notes")
    ctx.db.log_action("file.delete", "denied")
    window.go_to(6)
    wait_until(lambda: window.activity.table.rowCount() == 2)
    window.activity.search.setText("denied")
    assert window.activity.count.text() == "1 shown"


def test_animation_stops_when_hidden(window, monkeypatch):
    monkeypatch.setattr("app.ui.widgets.animated.animations_enabled", lambda: True)
    window.go_to(1)
    assert not window.dashboard.avatar.running
    window.go_to(0)
    assert window.dashboard.avatar.running


def test_every_state_can_be_painted(window):
    for state in AssistantState:
        window.chat.set_state(state)
        assert state.value in window.dashboard.status.text()
        assert not window.dashboard.avatar.grab().isNull()


def test_small_window_layout(window):
    window.resize(860, 600)
    assert window.sidebar.compact and not window.dashboard.side.isVisible()
    window.resize(1320, 800)
    assert not window.sidebar.compact and window.dashboard.side.isVisible()


@pytest.mark.parametrize("hour,text", [(8, "morning"), (13, "afternoon"), (20, "evening"), (2, "evening")])
def test_greeting(hour, text):
    assert text in greeting(hour)


def test_suggestion_starts_a_chat(window):
    view = window.dashboard.chat_panel.view
    button = view.suggestions[0]
    assert button.isVisible()
    button.click()
    assert window.chat.messages[0].text == button.text().strip() and not button.isVisible()


def test_portrait_makes_room_for_messages(window):
    large = window.dashboard.avatar.width()
    window.chat.send("hi")
    wait_until(lambda: window.dashboard.avatar.width() < large * 0.7)
    wait_until(lambda: not window.chat.busy)
    window.chat.new()
    wait_until(lambda: window.dashboard.avatar.width() == large)


def test_portrait_and_waves_follow_the_voice(window):
    home = window.dashboard
    window.chat.set_state(AssistantState.SPEAKING)
    window.voice.level.emit(0.8)
    for part in (home.avatar, home.visualizer):
        part.advance(0.1)
        assert part._level > 0.4
    window.chat.set_state(AssistantState.IDLE)
    for _ in range(40):
        home.avatar.advance(0.1)
    assert home.avatar._level < 0.01


def test_animation_rests_while_another_app_is_in_front(window, monkeypatch):
    avatar = window.dashboard.avatar
    monkeypatch.setattr(window, "isActiveWindow", lambda: False)
    window.chat.set_state(AssistantState.IDLE)
    clock = avatar.clock
    avatar._tick()
    assert avatar.clock == clock
    window.chat.set_state(AssistantState.SPEAKING)  # she can still be seen speaking
    QTest.qWait(40)  # the Windows clock moves in steps of 16 ms
    avatar._tick()
    assert avatar.clock > clock
