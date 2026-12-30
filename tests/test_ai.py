import asyncio
import socket
import subprocess
import sys
from datetime import datetime

import pytest

from app.ai.client import AIClient, AIConfig
from app.ai.prompt import MAX_CONTEXT_CHARS, NATIVE_SCRIPT_RULE, build_messages, system_prompt
from app.core.async_worker import AsyncWorker
from app.core.conversation import Message, Role
from app.core.errors import AIError
from app.security.secrets import CUSTOM_AI_KEY, GROQ_API_KEY, OPENAI_API_KEY
from app.services.preferences import KEY_HOSTS, PROVIDER_URLS, AIPreferences, Provider, VoicePreferences


def ask(ctx, text):
    """Return (text received, problem)."""
    async def run():
        parts = []
        try:
            async for piece in ctx.ai.reply([Message(Role.USER, text)]):
                parts.append(piece)
        except AIError as exc:
            return "".join(parts), str(exc)
        return "".join(parts), ""
    return ctx.ai.worker.submit(run()).result(timeout=20)


# Prompt and context

def test_prompt_has_identity_language_and_limits():
    text = system_prompt("hinglish", datetime(2026, 12, 22, 9, 5))
    for part in ("Sanika", "Sandeep", "Kampoori", "Roman letters", "Tuesday, 22 December 2026, 09:05",
                 "Never claim to have done it"):
        assert part in text


def test_context_keeps_newest_and_skips_notices():
    history = [Message(Role.USER, "q1"), Message(Role.ASSISTANT, "a1"), Message(Role.NOTICE, "err"),
               Message(Role.USER, "q2"), Message(Role.ASSISTANT, "a2"), Message(Role.USER, "q3")]
    assert [m["content"] for m in build_messages(history, "auto", 100)[1:]] == ["q1", "a1", "q2", "a2", "q3"]
    # Four would start with an answer, so that answer is dropped.
    assert [m["content"] for m in build_messages(history, "auto", 4)[1:]] == ["q2", "a2", "q3"]


def test_context_has_a_size_limit_but_always_keeps_the_question():
    big = "x" * (MAX_CONTEXT_CHARS - 10)
    history = [Message(Role.USER, big), Message(Role.USER, big), Message(Role.USER, "last")]
    assert [len(m["content"]) for m in build_messages(history, "auto", 50)[1:]] == [len(big), 4]
    assert len(build_messages([Message(Role.USER, big * 2)], "auto", 50)) == 2


# Talking to a server

def test_reply_streams_in_pieces_with_hindi(ctx, online):
    assert ask(ctx, "hi") == ("Namaste Sandeep! **कैसे** हैं?", "")
    sent = online.requests[0]
    assert sent["stream"] and sent["model"] == "m1"
    assert sent["messages"][0]["role"] == "system"
    assert "reasoning_effort" not in sent and "store" not in sent  # OpenAI-only options


@pytest.mark.parametrize("question,expected", [
    ("bad key", "rejected the API key"), ("no credit", "no API credit"),
    ("too long", "Start a new chat"), ("no model", "was not found"),
    ("broken", "having a problem"), ("limit", "length limit"), ("cut", "before the reply was complete"),
])
def test_problems_are_explained(ctx, online, question, expected):
    text, problem = ask(ctx, question)
    assert expected in problem and "secret server text" not in problem
    if question in ("limit", "cut"):
        assert text.startswith("Namaste")  # what arrived is kept


def test_short_outage_is_retried(ctx, online):
    online.failures = 2
    assert ask(ctx, "hi")[1] == "" and len(online.requests) == 3


def test_no_connection(ctx):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{s.getsockname()[1]}/v1"
    AIPreferences(provider=Provider.CUSTOM, base_url=url, model="m").save(ctx.db)
    assert "could not be reached" in ask(ctx, "hi")[1]


@pytest.mark.parametrize("rejects", [False, True])
def test_openai_options_and_older_models(fake_ai, rejects):
    fake_ai.reject_thinking = rejects
    worker = AsyncWorker()

    async def run():
        client = AIClient(AIConfig(Provider.OPENAI, fake_ai.url, "m", "k", "low"))
        out = [["".join([p async for p in client.stream([{"role": "user", "content": "hi"}])])]
               for _ in range(2)]
        await client.close()
        return out

    assert all(r[0].startswith("Namaste") for r in worker.submit(run()).result(20))
    worker.stop()
    assert fake_ai.requests[0]["store"] is False
    sent = ["reasoning_effort" in r for r in fake_ai.requests]
    assert sent == ([True, False, False] if rejects else [True, True])


# Keys

def test_openai_key_is_never_sent_to_another_service(ctx, online):
    ctx.secrets.set(OPENAI_API_KEY, "openai-key")
    ask(ctx, "hi")
    assert "openai-key" not in online.keys[-1]
    ctx.secrets.set(CUSTOM_AI_KEY, "other-key")  # picked up without a restart
    ask(ctx, "hi")
    assert online.keys[-1] == "Bearer other-key"


def test_key_is_hidden_in_config():
    assert "k123" not in repr(AIConfig(Provider.OPENAI, "u", "m", "k123"))


def test_missing_setup_is_explained(ctx):
    assert "Groq API key" in ctx.ai.problem()
    assert "Groq API key" in ask(ctx, "hi")[1]
    ctx.secrets.set(GROQ_API_KEY, "k")
    assert ctx.ai.problem() is None
    AIPreferences(provider=Provider.OPENAI, base_url=PROVIDER_URLS[Provider.OPENAI], model="m").save(ctx.db)
    assert "OpenAI API key" in ctx.ai.problem()


# Groq, the free service

@pytest.fixture
def groq(ctx, fake_ai, monkeypatch):
    monkeypatch.setitem(KEY_HOSTS, Provider.GROQ, "127.0.0.1")
    ctx.secrets.set(GROQ_API_KEY, "groq-key")
    AIPreferences(base_url=fake_ai.url, thinking="none").save(ctx.db)
    return fake_ai


def test_groq_chat(ctx, groq):
    assert ask(ctx, "hi") == ("Namaste Sandeep! **कैसे** हैं?", "")
    sent = groq.requests[0]
    assert sent["model"] == "openai/gpt-oss-120b" and groq.keys == ["Bearer groq-key"]
    assert sent["reasoning_effort"] == "low" and "store" not in sent


def test_groq_history_fits_the_free_limit(ctx, groq):
    history = [Message(Role.USER, "x" * 3000) for _ in range(9)] + [Message(Role.USER, "hi")]

    async def run():
        return [p async for p in ctx.ai.reply(history)]
    ctx.ai.worker.submit(run()).result(20)
    assert len(groq.requests[0]["messages"]) == 3  # instructions, one old message, the question


@pytest.mark.parametrize("question,expected", [("busy", "free limit"), ("too big", "too much text")])
def test_groq_limits_are_explained(ctx, groq, question, expected):
    assert expected in ask(ctx, question)[1]


def test_groq_key_stays_with_groq():
    with pytest.raises(ValueError, match="Other OpenAI-compatible"):
        AIPreferences(base_url="https://api.openai.com/v1")
    with pytest.raises(ValueError, match="Other OpenAI-compatible"):
        AIPreferences(base_url="https://api.groq.com.example.com/v1")


def test_model_list(ctx, online):
    assert ctx.ai.list_models() == ["m1", "m2"]


# Worker

def test_worker_stops_quickly_with_work_running():
    worker = AsyncWorker()
    future = worker.submit(asyncio.sleep(60))
    worker.stop()
    assert future.cancelled()
    with pytest.raises(RuntimeError):
        worker.submit(asyncio.sleep(0))


def test_startup_does_not_load_the_slow_library():
    code = "import sys, app.main, app.ui.main_window; sys.exit(bool({'openai', 'numpy', 'sounddevice'} & set(sys.modules)))"
    assert subprocess.run([sys.executable, "-c", code], timeout=60).returncode == 0


@pytest.mark.parametrize("installed,mode,spoken,expected", [
    (True, "voice", True, True), (True, "voice", False, False), (True, "always", False, True),
    (True, "never", True, False), (False, "voice", True, False)])
def test_hindi_script_only_when_the_natural_voice_reads(ctx, online, installed, mode, spoken, expected):
    ctx.ai.reads_naturally = lambda prefs: installed and prefs.natural_voice == "F3"
    VoicePreferences(speak_replies=mode).save(ctx.db)

    async def run():
        return [p async for p in ctx.ai.reply([Message(Role.USER, "hi")], spoken)]
    ctx.ai.worker.submit(run()).result(20)
    assert (NATIVE_SCRIPT_RULE in online.requests[0]["messages"][0]["content"]) is expected
