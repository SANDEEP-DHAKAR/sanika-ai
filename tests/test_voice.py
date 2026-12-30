import hashlib
import threading
import time

import numpy as np
import pytest

from app.ai.service import SPEECH_URLS
from app.config.settings import load_settings
from app.core.errors import AIError, VoiceError
from app.security.secrets import GROQ_API_KEY, OPENAI_API_KEY
from app.services.preferences import Provider
from app.voice.audio import Audio, from_wav, to_wav
from app.voice.recorder import record
from app.voice.speech import Speech
from app.voice.voice_files import HINDI, NATURAL, VoiceFile, VoicePack
from app.voice.text import SentenceReader, is_hindi, speakable
from tests.fake_audio import FakeMicrophone, FakeOutput, quiet, speech_like


# Text

@pytest.mark.parametrize("markdown,spoken", [
    ("**Namaste** Sandeep! 😀", "Namaste Sandeep!"),
    ("## शीर्षक", "शीर्षक"),
    ("- ek `code` item", "ek code item"),
    ("See [docs](https://x.com/a) or https://y.com/b", "See docs or link"),
    ("| A | B |", "A , B"), ("|---|:--|", ""), ("***", ""), ("😀", ""),
    ("my_file name", "my_file name"),
])
def test_markdown_becomes_speech(markdown, spoken):
    assert speakable(markdown) == spoken


def read_all(text, size):
    reader = SentenceReader()
    out = [s for i in range(0, len(text), size) for s in reader.feed(text[i:i + size])]
    return out + reader.finish()


@pytest.mark.parametrize("size", [1, 3, 1000])
def test_sentences_from_a_stream_skip_code(size):
    text = ("नमस्ते संदीप। कैसे हैं? Version 3.5 is out. Yeh dekho:\n```python\nx = 1. \nprint(x)! \n```\n"
            "1. Pehla kadam\n2. Doosra\n\nBas itna")
    assert read_all(text, size) == [
        "नमस्ते संदीप।", "कैसे हैं?", "Version 3.5 is out.", "Yeh dekho:", "1. Pehla kadam",
        "2. Doosra", "Bas itna"]


def test_script_detection():
    assert is_hindi("Python सीखो") and not is_hindi("Python seekho")


# Recording

class Source:
    def __init__(self, *parts):
        self.data, self.at = np.concatenate(parts), 0

    def read(self):
        frame = self.data[self.at:self.at + 480]
        self.at += 480
        return (frame if len(frame) == 480 else np.zeros(480, np.int16)).tobytes()


def rec(source, hold=False, finish=None, cancel=None):
    return record(source, finish or threading.Event(), cancel or threading.Event(), hold, lambda _: None)


def test_recording_stops_after_a_pause():
    source = Source(quiet(600), speech_like(1200), quiet(5000))
    sound = rec(source)
    seconds = len(sound) / 2 / 16_000
    assert 2.0 < seconds < 3.2  # speech, a short lead and the pause
    assert source.at / 16_000 < 3.6


def test_short_pause_does_not_cut_the_sentence():
    assert len(rec(Source(speech_like(600), quiet(500), speech_like(600), quiet(3000)))) / 32_000 > 2.3


def test_silence_gives_nothing_and_ends():
    source = Source(quiet(20_000))
    assert rec(source) is None and source.at / 16_000 < 8.2


def test_muted_microphone_is_explained():
    with pytest.raises(VoiceError, match="only silence"):
        rec(Source(np.zeros(16_000 * 10, np.int16)))


def test_hold_ignores_pauses_until_released():
    finish = threading.Event()
    source = Source(speech_like(500), quiet(2000), speech_like(500), quiet(2000))
    original = source.read
    source.read = lambda: (finish.set() if source.at > 16_000 * 4 else None, original())[1]
    assert len(rec(source, hold=True, finish=finish)) / 32_000 > 3.8


def test_cancel_returns_nothing():
    cancel = threading.Event()
    cancel.set()
    assert rec(Source(speech_like(1000)), cancel=cancel) is None


def test_wav_round_trip():
    samples = speech_like(100)
    audio = from_wav(to_wav(samples.tobytes()))
    assert audio.rate == 16_000 and np.array_equal(audio.samples, samples)


# Speaking

def speech(create, ends, volume=1.0):
    FakeOutput.played.clear()
    FakeOutput.closed.clear()
    return Speech(create, FakeOutput, volume, lambda _: None, ends.append)


def test_sentences_play_in_order_and_rate_changes():
    ends = []
    rates = {"a": 16_000, "b": 22_050}
    s = speech(lambda t: Audio(np.ones(1000, np.int16), rates[t]), ends)
    for t in "aba":
        s.add(t)
    s.finish()
    s.join(5)
    order = [r for i, (r, _) in enumerate(FakeOutput.played) if i == 0 or FakeOutput.played[i - 1][0] != r]
    assert order == [16_000, 22_050, 16_000] and ends == [""] and FakeOutput.closed == [False] * 3


def test_interruption_is_fast(monkeypatch):
    ends = []
    monkeypatch.setattr(FakeOutput, "block", threading.Event())
    s = speech(lambda t: Audio(np.ones(16_000 * 30, np.int16), 16_000), ends)
    s.add("long")
    while not FakeOutput.played:
        time.sleep(0.005)
    start = time.monotonic()
    s.stop()
    s.join(5)
    assert time.monotonic() - start < 0.5 and ends == [""] and FakeOutput.closed == [True]


def test_problem_is_reported_once_after_earlier_sentences():
    ends = []

    def create(text):
        if text == "bad":
            raise VoiceError("no voice")
        return Audio(np.ones(100, np.int16), 16_000)
    s = speech(create, ends)
    for t in ("ok", "bad", "never"):
        s.add(t)
    s.finish()
    s.join(5)
    assert ends == ["no voice"] and FakeOutput.played


# Real offline voices, without playing them

def test_windows_voice_makes_sound(ctx):
    audio = ctx.voice.synthesizer().speak("Namaste Sandeep")
    fast = ctx.voice.synthesizer().speak("Namaste Sandeep", speed=2.0)
    assert len(audio.samples) > audio.rate * 0.4 and np.abs(audio.samples).max() > 1000
    assert len(fast.samples) < len(audio.samples)


def test_hindi_voice_makes_sound(ctx):
    folder = load_settings().paths.voices
    if not HINDI.is_installed(folder):
        pytest.skip("Hindi voice not downloaded")
    ctx.voice.voices_dir = folder
    audio = ctx.voice.synthesizer().speak("नमस्ते संदीप")
    assert len(audio.samples) > audio.rate * 0.5 and np.abs(audio.samples).max() > 1000


def test_missing_hindi_voice_is_explained(ctx):
    with pytest.raises(VoiceError, match="not installed"):
        ctx.voice.synthesizer().speak("नमस्ते")


def test_natural_voice_makes_sound_and_frees_memory(ctx):
    folder = load_settings().paths.voices
    if not NATURAL.is_installed(folder):
        pytest.skip("Natural voice not downloaded")
    ctx.voice.voices_dir = folder
    synthesizer = ctx.voice.synthesizer()
    slow = synthesizer.speak("नमस्ते संदीप, आपका code ready है।", natural_voice="F3")
    fast = synthesizer.speak("नमस्ते संदीप, आपका code ready है।", speed=1.5, natural_voice="F3")
    assert slow.rate == 44_100 and np.abs(slow.samples).max() > 3000
    assert len(slow.samples) > slow.rate and len(fast.samples) < len(slow.samples)
    assert len(synthesizer.speak("All done \u2603 ok", natural_voice="F3").samples)
    ctx.voice.close()
    assert synthesizer._natural is None


@pytest.fixture
def pack():
    files = [VoiceFile(n, len(d), hashlib.sha256(d).hexdigest())
             for n, d in (("a/one.bin", b"good voice"), ("two.json", b"{}"))]
    return VoicePack("Test", "https://example.test/", "test", tuple(files))


@pytest.mark.parametrize("content,ok", [(b"good voice", True), (b"bad  voice", False)])
def test_download_checks_every_file(tmp_path, monkeypatch, pack, content, ok):
    import httpx2
    real, asked, percents = httpx2.Client, [], []

    def answer(request):
        asked.append(request.url.path)
        return httpx2.Response(200, content=b"{}" if request.url.path.endswith(".json") else content)
    monkeypatch.setattr(httpx2, "Client", lambda **k: real(transport=httpx2.MockTransport(answer), **k))
    if ok:
        pack.download(tmp_path, percents.append)
        assert percents[-1] == 100
        (tmp_path / "test/two.json").unlink()
        pack.download(tmp_path)
        assert asked == ["/a/one.bin", "/two.json", "/two.json"]  # complete files are kept
    else:
        with pytest.raises(VoiceError, match="damaged"):
            pack.download(tmp_path)
    assert pack.is_installed(tmp_path) is ok and not list(tmp_path.rglob("*.partial"))


# Speech to text

def test_transcription_request(ctx, fake_ai, monkeypatch):
    monkeypatch.setitem(SPEECH_URLS, Provider.OPENAI, fake_ai.url)
    with pytest.raises(AIError, match="Groq API key"):
        ctx.ai.transcribe(b"x")
    ctx.secrets.set(OPENAI_API_KEY, "k")
    assert ctx.ai.transcribe(to_wav(speech_like(200).tobytes())) == "नमस्ते सानिका"
    sent = fake_ai.uploads[0]
    for part in (b"RIFF", b"gpt-transcribe", b"Sandeep", b'name="languages[]"', b"speech.wav"):
        assert part in sent
    fake_ai.heard = "bad key"
    with pytest.raises(AIError, match="rejected the API key"):
        ctx.ai.transcribe(b"RIFF")


@pytest.mark.parametrize("languages,requests", [
    (["hindi"], 1), (["english"], 1), (["urdu", "hindi"], 2)])
def test_free_transcription_and_urdu_mixup(ctx, fake_ai, monkeypatch, languages, requests):
    monkeypatch.setitem(SPEECH_URLS, Provider.GROQ, fake_ai.url)
    ctx.secrets.set(GROQ_API_KEY, "groq-key")
    ctx.secrets.set(OPENAI_API_KEY, "openai-key")  # the chosen service, Groq, is used
    fake_ai.languages = languages
    assert ctx.ai.transcribe(to_wav(speech_like(200).tobytes())) == "नमस्ते सानिका"
    assert len(fake_ai.uploads) == requests and set(fake_ai.keys) == {"Bearer groq-key"}
    assert b"whisper-large-v3" in fake_ai.uploads[0] and b'name="language"' not in fake_ai.uploads[0]
    assert requests == 1 or b'name="language"' in fake_ai.uploads[1]


def test_microphone_is_closed_even_after_an_error(ctx, monkeypatch):
    monkeypatch.setattr(FakeMicrophone, "sound", np.zeros(16_000 * 10, np.int16))
    with pytest.raises(VoiceError):
        ctx.voice.listen(threading.Event(), threading.Event(), False, lambda _: None)
    assert FakeMicrophone.open_now == 0


# One steady voice

def _spoken_pieces(sentences, join, gap=0.0):
    from app.voice.speech import Speech
    from tests.fake_audio import FakeOutput
    pieces, done = [], threading.Event()

    def create(text):
        pieces.append(text)
        return Audio(np.ones(160, np.int16), 16_000)
    speech = Speech(create, FakeOutput, 1.0, lambda _: None, lambda _: done.set(), join=join)
    for sentence in sentences:
        speech.add(sentence)
        time.sleep(gap)
    speech.finish()
    assert done.wait(10)
    return pieces


def test_short_sentences_are_spoken_in_one_breath():
    words = ["Hello संदीप!", "मैं सानिका हूँ।", "आज क्या plan है?"]
    # The first breath is short, so that she begins soon.
    assert _spoken_pieces(words, join=True) == [" ".join(words[:2]), words[2]]
    assert _spoken_pieces(words, join=False) == words


def test_long_replies_are_split_and_nothing_is_lost():
    words = [f"यह वाक्य नंबर {i} है और थोड़ा लंबा है।" for i in range(20)]
    pieces = _spoken_pieces(words, join=True)
    assert " ".join(pieces) == " ".join(words)
    assert 1 < len(pieces) < 10 and max(map(len, pieces)) <= 170


def test_a_short_text_does_not_wait_for_long():
    assert _spoken_pieces(["एक मिनट।", "यह रहा जवाब।"], join=True, gap=0.9) == ["एक मिनट।", "यह रहा जवाब।"]
