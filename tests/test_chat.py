"""The chat window talking to the fake AI server."""

import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest

from app.core.assistant_state import AssistantState
from app.core.conversation import Role
from app.ui.main_window import MainWindow
from app.ui.widgets.markdown_view import MarkdownView
from tests.helpers import wait_until


@pytest.fixture
def window(qt, ctx, online):
    w = MainWindow(ctx)
    w.resize(1320, 800)
    w.show()
    wait_until(lambda: w.chat.state is AssistantState.IDLE and not w._syncing)
    yield w
    w.close()
    w.deleteLater()


def roles(window):
    return [m.role for m in window.chat.messages]


def done(window):
    wait_until(lambda: not window.chat.busy)


def test_reply_appears_and_state_follows(window):
    seen = []
    window.chat.state_changed.connect(seen.append)
    window.chat.send("hi")
    done(window)
    assert window.chat.messages[-1].text == "Namaste Sandeep! **कैसे** हैं?"
    shown = window.dashboard.chat_panel.view.bubbles[-1].text.toPlainText()
    assert shown == "Namaste Sandeep! कैसे हैं?"
    assert seen[:2] == [AssistantState.THINKING, AssistantState.WRITING]
    assert window.chat.state is AssistantState.IDLE


def test_conversation_context_is_sent(window, online):
    for text in ("hi", "again"):
        window.chat.send(text)
        done(window)
    assert [m["role"] for m in online.requests[-1]["messages"]] == ["system", "user", "assistant", "user"]


def test_stop_keeps_text_and_closes_connection(window, online):
    composer = window.dashboard.chat_panel.composer
    window.chat.send("slow")
    wait_until(lambda: "word" in window.chat.messages[-1].text)
    composer.input.setPlainText("next question")
    QTest.keyClick(composer.input, Qt.Key.Key_Return)  # ignored while busy, text kept
    assert composer.input.toPlainText() == "next question"
    composer.send.click()
    assert not window.chat.busy
    assert roles(window) == [Role.USER, Role.ASSISTANT, Role.NOTICE]
    assert online.hung_up.wait(3)


def test_failure_then_try_again(window, online):
    window.chat.send("broken")
    done(window)
    assert roles(window) == [Role.USER, Role.NOTICE]
    window.chat.messages[0].text = "hi"  # the server works again
    window.dashboard.chat_panel.view.bubbles[-1].retry_button.click()
    done(window)
    assert roles(window) == [Role.USER, Role.ASSISTANT]
    assert len(window.dashboard.chat_panel.view.bubbles) == 2


def test_empty_reply_is_reported(window):
    window.chat.send("empty")
    done(window)
    assert "empty reply" in window.chat.messages[-1].text


def test_switching_chat_during_a_reply(window):
    window.chat.send("slow")
    first = window.chat.conversations.current
    wait_until(lambda: "word" in first.messages[-1].text)
    window.chat.new()
    length = len(first.messages[1].text)
    wait_until(lambda: len(first.messages[1].text) > length)  # continues in its own chat
    assert window.chat.messages == [] and window.dashboard.chat_panel.view.bubbles == []
    window.chat.stop()
    assert window.chat.messages == [] and first.messages[-1].role is Role.NOTICE


def test_hidden_screen_catches_up(window):
    window.chat.send("hi")
    done(window)
    window.go_to(1)
    assert "Sandeep" in window.chat_screen.panel.view.bubbles[-1].text.toPlainText()


def test_closing_during_a_reply_is_quick(window):
    window.chat.send("slow")
    wait_until(lambda: "word" in window.chat.messages[-1].text)
    start = time.monotonic()
    window.close()
    window._ctx.close()
    assert time.monotonic() - start < 3


def test_settings_check_lists_models(window):
    page = window.ai_settings
    page.save.click()
    wait_until(lambda: page.result.text() == "Saved and connected")
    assert [page.model.itemText(i) for i in range(page.model.count())] == ["m1", "m2"]
    assert page.model.currentText() == "m1"


def test_reply_cannot_load_images_or_html(qt, tmp_path):
    picture = QImage(60, 60, QImage.Format.Format_RGB32)
    picture.fill(QColor("red"))
    file = tmp_path / "red.png"
    picture.save(str(file))
    view = MarkdownView()
    view.show_markdown(f"![a]({file.as_posix()}) ![b]({file.as_uri()}) <b>x</b> <img src='{file.as_uri()}'>")
    view.fit(400)
    shot = view.grab().toImage()
    red = sum(shot.pixelColor(x, y).red() > 200 and shot.pixelColor(x, y).green() < 60
              for x in range(shot.width()) for y in range(shot.height()))
    assert red == 0 and "<b>x</b>" in view.toPlainText()


def test_only_web_links_open(qt, monkeypatch):
    opened = []
    monkeypatch.setattr("app.ui.widgets.markdown_view.QDesktopServices.openUrl", opened.append)
    from PySide6.QtCore import QUrl
    for url in ("file:///C:/Windows/System32/calc.exe", "ms-settings:", "https://example.com"):
        MarkdownView._open_link(QUrl(url))
    assert [u.toString() for u in opened] == ["https://example.com"]


def test_code_and_tables_are_formatted(qt):
    view = MarkdownView()
    view.show_markdown("hi `x`\n\n```python\na = 1\nb = 2\n```\n\n| A | B |\n|---|---|\n| c | d |")
    blocks, block = {}, view.document().begin()
    while block.isValid():
        blocks[block.text()] = block
        block = block.next()
    weight = {name: next(iter(blocks[name].begin())).fragment().charFormat().fontWeight()
              for name in ("A", "B", "c")}
    assert weight["A"] == weight["B"] == 700 and weight["c"] == 400
    assert blocks["a = 1"].blockFormat().topMargin() > 0
    assert blocks["b = 2"].blockFormat().topMargin() == 0


def test_a_chat_reaches_the_cloud_soon(window, ctx, online, tmp_path, monkeypatch):
    from app.services.preferences import SyncPreferences
    from tests.test_sync import FakeCloud
    SyncPreferences(chats=True).save(ctx.db)
    cloud = FakeCloud(tmp_path / "cloud.db")
    ctx.sync.use_cloud(cloud)
    window._soon.setInterval(50)
    window.chat.send("hi")
    wait_until(lambda: len(cloud.rows("messages")) == 2)
    # Without internet nothing is lost, and the chat goes on.
    cloud.online = False
    window.chat.send("again")
    wait_until(lambda: not window.chat.busy and window.dashboard.system.services["TiDB Cloud"].text() == "Waiting")
    assert len(window.chat.messages) == 4 and len(cloud.rows("messages")) == 2
    cloud.online = True
    window.sync()
    wait_until(lambda: len(cloud.rows("messages")) == 4)
