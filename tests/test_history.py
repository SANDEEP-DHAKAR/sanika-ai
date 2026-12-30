import sqlite3
from contextlib import closing

import pytest
from PySide6.QtWidgets import QInputDialog

from app.core.assistant_state import AssistantState
from app.core.context import AppContext
from app.core.conversation import Conversation, Role
from app.database import migrations
from app.database.backup import list_backups
from app.services.preferences import SyncPreferences
from app.services.sync import SyncService
from app.ui.main_window import MainWindow
from app.ui.widgets.chat_view import PAGE
from tests.helpers import wait_until
from tests.test_sync import FakeCloud


def store_chat(ctx, *texts):
    chat = Conversation()
    for i, text in enumerate(texts):
        message = chat.add(Role.ASSISTANT if i % 2 else Role.USER, text)
        ctx.history.save_message(chat.id, chat.title, chat.last_at, message)
    return chat


def open_window(ctx):
    w = MainWindow(ctx)
    w.resize(1320, 800)
    w.show()
    wait_until(lambda: w.chat.state is AssistantState.IDLE and not w._syncing)
    return w


@pytest.fixture
def window(qt, ctx, online):
    w = open_window(ctx)
    yield w
    w.close()
    w.deleteLater()


def bubbles(window):
    return [b.message.text for b in window.dashboard.chat_panel.view.bubbles]


# Storage

def test_messages_keep_order_and_text(ctx):
    texts = [f"संदेश {i} 😀" for i in range(30)]
    chat = store_chat(ctx, *texts)
    assert [m.text for m in ctx.history.messages(chat.id)] == texts
    assert ctx.history.conversations()[0].title == texts[0]


def test_search_titles_text_and_special_characters(ctx):
    a = store_chat(ctx, "Python sikhao", "Zaroor, list se shuru karte hain")
    b = store_chat(ctx, "Aaj ka mausam", "बारिश होगी, 100% pakka")
    find = ctx.history.search
    assert find("PYTHON") == {a.id} and find("list zaroor") == {a.id}
    assert find("बारिश") == {b.id} and find("100%") == {b.id}
    assert find("%") == {b.id} and find("_") == set() and find("python mausam") == set()


def test_delete_erases_the_text_from_the_database(ctx):
    chat = store_chat(ctx, "bahut private baat", "ok")
    ctx.history.delete(chat.id)
    assert ctx.history.conversations() == [] and ctx.history.search("private") == set()
    with closing(sqlite3.connect(ctx.paths.database)) as conn:
        assert conn.execute("SELECT count(*) FROM messages WHERE text != ''").fetchone()[0] == 0
    # A reply that arrives late must not bring it back.
    ctx.history.save_message(chat.id, chat.title, chat.last_at, chat.add(Role.ASSISTANT, "late"))
    assert ctx.history.messages(chat.id) == []


def test_upgrade_from_version_1_keeps_data_and_makes_a_backup(settings, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS[:1])
        migrations.migrate(settings.paths.database)
    with closing(sqlite3.connect(settings.paths.database)) as conn:
        conn.execute("INSERT INTO settings VALUES ('a', 1, 0, 1, '5')")
        conn.commit()
    ctx = AppContext(settings)
    assert ctx.db.get_setting("a") == 5 and ctx.history.conversations() == []
    assert list_backups(settings.paths.backups)
    ctx.close()


# Sync

def test_chats_reach_the_cloud_only_with_permission(ctx, tmp_path):
    cloud = FakeCloud(tmp_path / "cloud.db")
    service = SyncService(ctx.db, cloud)
    chat = store_chat(ctx, "secret", "ok")
    service.sync()
    assert cloud.rows("messages") == {} and cloud.rows("conversations") == {}
    SyncPreferences(chats=True).save(ctx.db)
    service.sync()
    assert {r["text"] for r in cloud.rows("messages").values()} == {"secret", "ok"}
    ctx.history.delete(chat.id)
    service.sync()
    assert all(r["deleted"] and r["text"] == "" for r in cloud.rows("messages").values())
    cloud.close()


# Window

def test_chat_survives_restart(qt, ctx, online):
    first = open_window(ctx)
    first.chat.send("hi")
    wait_until(lambda: not first.chat.busy)
    first.close()  # must finish saving
    second = open_window(ctx)
    wait_until(lambda: len(second.chat.conversations.items) == 2)
    assert second.chat.messages == []  # starts with a fresh chat
    second.chat.select(second.chat.conversations.items[1].id)
    wait_until(lambda: bubbles(second) == ["hi", "Namaste Sandeep! **कैसे** हैं?"])
    second.chat.send("again")
    wait_until(lambda: not second.chat.busy)
    assert [m["content"] for m in online.requests[-1]["messages"]][1] == "hi"  # context restored
    second.close()


def test_closing_during_a_reply_saves_what_arrived(qt, ctx, online):
    w = open_window(ctx)
    w.chat.send("slow")
    wait_until(lambda: "word" in w.chat.messages[-1].text)
    chat_id = w.chat.conversations.current.id
    w.close()
    saved = ctx.history.messages(chat_id)
    assert [m.role for m in saved] == [Role.USER, Role.ASSISTANT] and "word" in saved[1].text


def test_unanswered_question_can_be_retried_later(ctx, window):
    chat = store_chat(ctx, "hi")
    window.chat.load_list()
    wait_until(lambda: window.chat.conversations.find(chat.id))
    window.chat.select(chat.id)
    wait_until(lambda: window.chat.conversations.current.id == chat.id)
    window.chat.retry()
    wait_until(lambda: not window.chat.busy)
    assert [m.role for m in window.chat.messages] == [Role.USER, Role.ASSISTANT]


def test_retry_replaces_the_stored_partial_reply(ctx, window):
    window.chat.send("cut")
    wait_until(lambda: not window.chat.busy)
    window.chat.messages[0].text = "hi"
    window.chat.retry()
    wait_until(lambda: not window.chat.busy)
    chat_id = window.chat.conversations.current.id
    wait_until(lambda: window.chat._disk._pool.activeThreadCount() == 0)
    assert [m.role for m in ctx.history.messages(chat_id)] == [Role.USER, Role.ASSISTANT]


def test_rename_search_and_delete_in_the_list(ctx, window, monkeypatch):
    for text in ("alpha", "beta"):
        window.chat.new()
        window.chat.send(text)
        wait_until(lambda: not window.chat.busy)
    from app.ui.widgets.history_list import HistoryList
    panel = window.dashboard.findChild(HistoryList)
    titles = lambda: [panel.list.item(i).text() for i in range(panel.list.count())]
    assert titles() == ["beta", "alpha"]
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("  Naya   naam ", True))
    panel.rename(window.chat.conversations.current)
    assert titles() == ["Naya naam", "alpha"]
    panel.search.setText("alpha")
    wait_until(lambda: titles() == ["alpha"])
    panel.search.setText("kuch nahi")
    wait_until(lambda: panel.status.text() == "No chat found")
    panel.search.clear()
    wait_until(lambda: len(titles()) == 2)
    window.chat.delete(window.chat.conversations.current.id)
    assert titles() == ["New chat", "alpha"] and bubbles(window) == []
    window.chat.load_list()
    wait_until(lambda: [c.title for c in ctx.history.conversations()] == ["alpha"])


def test_deleting_the_chat_that_is_replying(ctx, window):
    window.chat.send("slow")
    wait_until(lambda: "word" in window.chat.messages[-1].text)
    window.chat.delete(window.chat.conversations.current.id)
    assert not window.chat.busy and window.chat.messages == []
    wait_until(lambda: ctx.history.conversations() == [])


def test_fast_clicks_open_the_last_choice(ctx, window):
    a, b = store_chat(ctx, "a", "1"), store_chat(ctx, "b", "2")
    window.chat.load_list()
    wait_until(lambda: window.chat.conversations.find(b.id))
    window.chat.select(a.id)
    window.chat.select(b.id)
    wait_until(lambda: window.chat.conversations.find(b.id).loaded)
    assert bubbles(window) == ["b", "2"]


def test_long_chat_is_drawn_in_parts(ctx, window):
    chat = store_chat(ctx, *[str(i) for i in range(PAGE + 10)])
    window.chat.load_list()
    wait_until(lambda: window.chat.conversations.find(chat.id))
    window.chat.select(chat.id)
    wait_until(lambda: len(bubbles(window)) == PAGE)
    view = window.dashboard.chat_panel.view
    assert view.earlier.isVisible()
    view.earlier.click()
    assert bubbles(window) == [str(i) for i in range(PAGE + 10)] and not view.earlier.isVisible()


def test_failed_save_is_reported(window, ctx, monkeypatch):
    def broken(*_args):
        raise OSError("disk full")
    monkeypatch.setattr(ctx.history, "save_message", broken)
    window.chat.send("hi")
    wait_until(lambda: any("could not be saved" in m.text for m in window.chat.messages))
