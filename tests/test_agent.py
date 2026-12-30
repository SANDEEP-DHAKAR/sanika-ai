"""The AI using tools, from its request to the question on the screen."""

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from app.core.assistant_state import AssistantState
from app.core.conversation import Message, Role
from app.core.errors import AIError
from app.security.secrets import GROQ_API_KEY
from app.services.preferences import AIPreferences, PermissionPreferences
from app.tools.base import Question
from app.ui.main_window import MainWindow
from app.ui.widgets.permission_dialog import PermissionDialog
from tests.helpers import wait_until
from tests.test_ai import groq  # noqa: F401  (fixture)
from tests.test_tools import User


def ask(ctx, text, user=None):
    async def run():
        out = []
        async for piece in ctx.ai.reply([Message(Role.USER, text)], turn=(user or User()).turn):
            out.append(piece)
        return "".join(out)
    return ctx.ai.worker.submit(run()).result(30)


def test_tool_result_goes_back_to_the_ai(ctx, online):
    online.script = ["Let me look.", [("pc_status", {})]]
    online.script = [[("pc_status", {}), ("no_such", {})], "All good"]
    assert ask(ctx, "how is my pc") == "All good"
    first, second = online.requests
    assert "pc_status" in [t["function"]["name"] for t in first["tools"]]
    call, one, two = second["messages"][-3:]
    assert [c["function"]["name"] for c in call["tool_calls"]] == ["pc_status", "no_such"]
    assert one["tool_call_id"] == "call0" and "Memory:" in one["content"]
    assert two["content"].startswith("Error")


def test_without_a_turn_there_are_no_tools(ctx, online):
    async def run():
        return [p async for p in ctx.ai.reply([Message(Role.USER, "hi")])]
    ctx.ai.worker.submit(run()).result(20)
    assert "tools" not in online.requests[0]


def test_model_without_tools_still_chats(ctx, online):
    online.reject_tools = True
    assert ask(ctx, "hi").startswith("Namaste")
    assert "You have no tools" in online.requests[-1]["messages"][0]["content"]
    ask(ctx, "hi")
    assert len(online.requests) == 3  # remembered, so the refused request is not repeated


def test_invalid_tool_call_is_tried_again(ctx, online):
    online.script = ["bad tool call", "Fine now"]
    assert ask(ctx, "x") == "Fine now"


def test_endless_tool_use_is_stopped(ctx, online):
    online.script = [[("pc_status", {})]] * 50
    ctx.pc._status = lambda *_: __import__("app.tools.base", fromlist=["Plan"]).Plan(lambda _s: "ok", None)
    with pytest.raises(AIError, match="too many steps"):
        ask(ctx, "x")
    assert len(online.requests) == 10


def test_second_free_model_helps_out(ctx, groq):  # noqa: F811
    groq.full_models = {"openai/gpt-oss-120b"}
    assert ask(ctx, "hi").startswith("Namaste")
    assert [r["model"] for r in groq.requests] == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
    groq.full_models.add("openai/gpt-oss-20b")
    with pytest.raises(AIError, match="free limit"):
        ask(ctx, "hi")


def test_requests_fit_the_free_limit(ctx, groq, tmp_path):  # noqa: F811
    """A long task must stay below 8,000 tokens per minute, about 4 characters each."""
    import json
    folder = tmp_path / "work"
    folder.mkdir()
    (folder / "big.txt").write_text("some words here\n" * 5000)
    PermissionPreferences(folders=(str(folder.resolve()),)).save(ctx.db)
    groq.script = [[("read_file", {"path": "big.txt"})]] * 6 + ["done"]
    assert ask(ctx, "read it") == "done"
    assert max(len(json.dumps(r, ensure_ascii=False)) for r in groq.requests) < 24_000


# On the screen

@pytest.fixture
def window(qt, ctx, online, tmp_path):
    folder = tmp_path / "work"
    folder.mkdir()
    (folder / "a.txt").write_text("one\n")
    PermissionPreferences(folders=(str(folder.resolve()),)).save(ctx.db)
    w = MainWindow(ctx)
    w.work = folder
    w.show()
    wait_until(lambda: w.chat.state is AssistantState.IDLE and not w._syncing)
    yield w
    w.close()
    w.deleteLater()


def start_edit(window, online):
    online.script = [[("edit_file", {"path": "a.txt", "old": "one", "new": "two"})], "Finished."]
    window.chat.send("change it")
    wait_until(lambda: window.question is not None and window.question.isVisible())


def test_change_waits_for_the_button(window, online):
    start_edit(window, online)
    assert "+two" in window.question.detail.toPlainText()
    assert (window.work / "a.txt").read_text() == "one\n"
    assert "Waiting for your permission" in window.dashboard.chat_panel.view.bubbles[-1].text.toPlainText()
    window.question.yes.click()
    wait_until(lambda: not window.chat.busy)
    assert (window.work / "a.txt").read_text() == "two\n"
    assert window.chat.messages[-1].text == "Finished." and window.question is None


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Escape])
def test_enter_and_escape_do_not_allow(window, online, key):
    start_edit(window, online)
    QTest.keyClick(window.question, key)
    wait_until(lambda: not window.chat.busy)
    assert (window.work / "a.txt").read_text() == "one\n"
    # The app answers this itself, so the AI cannot claim that it was done.
    assert window.chat.messages[-1].text == "Theek hai, yeh maine nahi kiya." and len(online.requests) == 1


def test_stop_closes_the_question(window, online):
    start_edit(window, online)
    window.chat.stop()
    assert window.question is None and not window.chat.busy
    assert (window.work / "a.txt").read_text() == "one\n"
    online.script = []
    window.chat.send("hi")
    wait_until(lambda: not window.chat.busy)
    assert window.chat.messages[-1].text.startswith("Namaste")


def test_closing_the_window_while_asked(window, online):
    start_edit(window, online)
    window.close()
    window._ctx.close()
    assert (window.work / "a.txt").read_text() == "one\n"


def test_sources_are_listed_but_not_spoken(window, online, monkeypatch):
    monkeypatch.setattr("app.tools.web.WebTools._instant", lambda _self, _q: [
        ("A [title]", "https://en.wikipedia.org/wiki/A_(b)", "text")])
    spoken = []
    window.chat.reply_text.connect(spoken.append)
    online.script = [[("web_search", {"query": "a"})], "Answer."]
    window.chat.send("look it up")
    wait_until(lambda: not window.chat.busy)
    assert "".join(spoken) == "Answer."
    assert window.chat.messages[-1].text.endswith("- [A title](<https://en.wikipedia.org/wiki/A_(b)>)")
    shown = window.dashboard.chat_panel.view.bubbles[-1].text
    assert "Sources" in shown.toPlainText() and "wiki/A_(b)" in shown.toHtml()


def test_screenshot(window, online, tmp_path):
    window._ctx.pc._pictures = tmp_path / "pictures"
    online.script = [[("take_screenshot", {})], "Saved it."]
    window.chat.send("screenshot")
    wait_until(lambda: window.question is not None)
    window.question.yes.click()
    wait_until(lambda: not window.chat.busy)
    assert len(list((tmp_path / "pictures").glob("*.png"))) == 1


def test_question_window_shows_always_only_if_offered(qt):
    assert PermissionDialog(Question("a", "b")).always is None
    assert PermissionDialog(Question("a", "b", always="Always open X")).always.text() == "Always open X"


def test_memory_screen(window, monkeypatch):
    page = window.memory
    window.go_to(2)
    page.text.setText("Likes tea")
    page.add.click()
    wait_until(lambda: len(page.items) == 1)
    page.text.setText("my password is tiger")
    page.add.click()
    wait_until(lambda: "never stores" in page.result.text())
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    page._delete(page.items[0])
    wait_until(lambda: page.items == [])


def test_automation_screen(window, tmp_path, monkeypatch):
    # The test folder is inside AppData, which is refused for the real user.
    monkeypatch.setattr("app.tools.places.Path.home", lambda: Path("C:/Users/nobody"))
    page = window.automation
    window.go_to(3)
    page.add_folder("C:/Windows")
    wait_until(lambda: "not allowed" in page.result.text())
    other = tmp_path / "other"
    other.mkdir()
    page.add_folder(str(other))
    wait_until(lambda: page.folders.count() == 2)
    page._remove("folders", str(other.resolve()))
    wait_until(lambda: page.folders.count() == 1)
    page.actions.click()
    wait_until(lambda: not PermissionPreferences.load(window._ctx.db).actions)
    assert len(PermissionPreferences.load(window._ctx.db).folders) == 1


def test_refusal_after_other_steps_and_in_each_language(ctx, online):
    from app.tools.base import Answer

    class Second(User):
        async def _ask(self, question):
            await super()._ask(question)
            return Answer.ONCE if len(self.questions) == 1 else Answer.NO
    for language, words in (("auto", "Isse pehle"), ("english", "earlier steps"), ("hindi", "इससे पहले")):
        AIPreferences.load(ctx.db).model_copy(update={"language": language}).save(ctx.db)
        online.script = [[("remember", {"kind": "fact", "text": f"Likes tea {language}"}),
                          ("remember", {"kind": "fact", "text": f"Likes coffee {language}"}),
                          ("remember", {"kind": "fact", "text": "never asked"})]]
        person = Second()
        assert words in ask(ctx, "x", person) and len(person.questions) == 2
    assert len(ctx.memory.all()) == 3


def test_answer_without_a_find_is_marked(window, online, monkeypatch):
    monkeypatch.setattr("app.tools.web.WebTools._instant", lambda _self, _q: [])
    online.script = [[("web_search", {"query": "a"})], "I think it is X."]
    window.chat.send("look it up")
    wait_until(lambda: not window.chat.busy)
    assert "may be wrong or old" in window.chat.messages[-1].text
