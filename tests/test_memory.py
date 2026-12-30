import asyncio
import json

import pytest

from app.memory.store import MemoryProblem
from app.security.secrets import TIDB_PASSWORD
from app.services.preferences import MemoryPreferences, SyncPreferences
from app.services.sync import SyncService
from tests.test_sync import FakeCloud
from tests.test_tools import User


def test_add_edit_delete_survive_restart(ctx, settings):
    from app.core.context import AppContext

    first = ctx.memory.add("preference", "  छोटे   जवाब पसंद हैं ")
    second = ctx.memory.add("fact", "Learns React")
    assert ctx.memory.add("fact", "learns react") == second  # no duplicates
    ctx.memory.update(first, "instruction", "Always be brief")
    ctx.memory.delete(second)
    again = AppContext(settings)
    assert [(m.category, m.text) for m in again.memory.all()] == [("instruction", "Always be brief")]
    again.close()
    with pytest.raises(MemoryProblem):
        ctx.memory.update(second, "fact", "x")
    assert "brief" not in "".join(a.detail for a in ctx.db.recent_actions())


@pytest.mark.parametrize("text", [
    "my password is tiger", "mera password hai sher", "ATM pin 4321", "OTP 998877", "card 4111 1111 1111 1111",
    "Aadhaar 1234 5678 9012", "PAN ABCDE1234F", "key gsk_abcdefgh123456", "मेरा पासवर्ड है शेर", "", "x" * 501])
def test_private_things_are_refused(ctx, text):
    with pytest.raises(MemoryProblem):
        ctx.memory.add("fact", text)
    assert ctx.memory.all() == []


@pytest.mark.parametrize("text", ["Forgets passwords easily", "Lives near pin code 302001", "Meeting on 22 12 2026"])
def test_ordinary_things_are_accepted(ctx, text):
    ctx.memory.add("fact", text)


def test_useful_memories_come_first(ctx):
    ctx.memory.add("instruction", "Answer briefly")
    ctx.memory.add("project", "SANIKA uses Python")
    for i in range(20):
        ctx.memory.add("fact", f"Unrelated thing number {i} " + "x" * 40)
    chosen = [m.text for m in ctx.memory.relevant("how is my python project", 200)]
    assert chosen[:2] == ["Answer briefly", "SANIKA uses Python"] and sum(map(len, chosen)) <= 200


def test_asking_rules(ctx):
    def remember(person, text):
        return asyncio.run(ctx.ai.toolbox.call(
            "remember", json.dumps({"kind": "fact", "text": text}), person.turn))
    from app.tools.base import Answer
    assert "said no" in remember(User(Answer.NO), "Likes tea") and ctx.memory.all() == []
    MemoryPreferences(ask_first=False).save(ctx.db)
    person = User()
    assert "Saved" in remember(person, "Likes tea") and person.questions == []
    remember(person, "Takes medicine at 9")
    assert len(person.questions) == 1  # sensitive
    person.turn.outside_text = True
    remember(person, "Likes coffee")
    assert len(person.questions) == 2
    assert "never stores" in remember(person, "password is tiger")
    short = ctx.memory.all()[0].id[:6]
    assert "Forgotten" in asyncio.run(ctx.ai.toolbox.call("forget", json.dumps({"id": short}), person.turn))
    assert len(ctx.memory.all()) == 2


def test_memory_reaches_the_ai_only_if_enabled(ctx, online):
    from tests.test_ai import ask

    ctx.memory.add("preference", "Likes short answers")
    ask(ctx, "hi")
    assert "Likes short answers" in online.requests[-1]["messages"][0]["content"]
    MemoryPreferences(enabled=False).save(ctx.db)
    ask(ctx, "hi")
    assert "Likes short answers" not in online.requests[-1]["messages"][0]["content"]


def test_memories_reach_the_cloud_only_if_allowed(ctx, tmp_path):
    cloud = FakeCloud(tmp_path / "cloud.db")
    service = SyncService(ctx.db, cloud)
    memory_id = ctx.memory.add("fact", "Private thing")
    service.sync()
    assert cloud.rows("memories") == {}
    SyncPreferences(chats=True).save(ctx.db)
    service.sync()
    assert cloud.rows("memories")[memory_id]["text"] == "Private thing"
    ctx.memory.delete(memory_id)
    service.sync()
    assert cloud.rows("memories")[memory_id]["text"] == ""
    cloud.close()
    assert ctx.secrets.get(TIDB_PASSWORD) is None
