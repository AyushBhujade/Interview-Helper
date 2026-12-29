import io
import wave

import httpx
import numpy as np
import pytest

from app.deepgram_client import DeepgramTranscriber
from app.groq_client import build_messages
from app.preprocess import FRAME_BYTES, Converter, Segmenter, pcm_to_wav
from app.worker import Session

VOICE = b"\x01" * FRAME_BYTES
QUIET = b"\x00" * FRAME_BYTES


def segmenter(**kwargs):
    return Segmenter(silence_ms=90, min_speech_ms=90, is_speech=lambda f: f[0] == 1, **kwargs)


def test_pause_ends_utterance():
    seg = segmenter()
    assert seg.feed(QUIET * 3 + VOICE * 5 + QUIET * 2) == []
    [utterance] = seg.feed(QUIET)
    assert VOICE * 5 in utterance


def test_brief_noise_is_dropped():
    assert segmenter().feed(VOICE + QUIET * 10) == []


def test_flush_ends_utterance_when_audio_stops():
    seg = segmenter()
    seg.feed(VOICE * 5)
    assert seg.flush() == [VOICE * 5]
    assert seg.flush() == []


def test_long_speech_is_split():
    assert len(segmenter(max_ms=150).feed(VOICE * 10)) == 2


def test_converts_stereo_48k_to_mono_16k():
    stereo = np.zeros((48000, 2), dtype=np.int16).tobytes()
    converter = Converter(48000, 2)
    out = b"".join(converter.convert(stereo) for _ in range(3))
    # The streaming resampler holds back a little audio.
    assert 2.8 * 32000 < len(out) <= 3 * 32000
    with wave.open(io.BytesIO(pcm_to_wav(out))) as wav:
        assert (wav.getframerate(), wav.getnchannels()) == (16000, 1)


def test_context_is_optional():
    system = build_messages("Why Python?", [])[0]["content"]
    assert "## Candidate resume" not in system and "## Job description" not in system
    system = build_messages("Why Python?", [], resume="Built APIs")[0]["content"]
    assert "Built APIs" in system and "## Job description" not in system


def test_history_precedes_question():
    messages = build_messages("Second?", [("First?", "Yes.")])
    assert [m["content"] for m in messages[1:]] == ["First?", "Yes.", "Second?"]


def test_older_turns_are_condensed_not_forgotten():
    history = [(f"Question {i}?", f"Answer {i}.") for i in range(10)]
    messages = build_messages("Why?", history)
    assert "Question 0?" in messages[0]["content"]
    assert "Question 4?" not in messages[0]["content"]
    assert messages[1]["content"] == "Question 4?"


def test_failed_answer_keeps_question_in_memory():
    class Failing:
        def stream_answer(self, messages):
            yield "Partial"
            raise RuntimeError("boom")

    history = []
    session = Session(None, Failing(), {}, 500, history, ("", ""))
    session.event.connect(lambda s, kind, text: kind == "error" and s.stop())
    session._questions.put("What is a list?")
    session._answer()
    assert history == [("What is a list?", "Partial")]


def test_deepgram_request_and_response():
    def handler(request):
        assert request.url.params["model"] == "nova-3"
        assert request.headers["Authorization"] == "Token k"
        assert request.content == b"wav"
        alternative = {"transcript": " Tell me about yourself. "}
        return httpx.Response(200, json={"results": {"channels": [{"alternatives": [alternative]}]}})

    stt = DeepgramTranscriber("k", transport=httpx.MockTransport(handler))
    assert stt.transcribe(b"wav") == "Tell me about yourself."


def test_deepgram_error_is_reported():
    transport = httpx.MockTransport(lambda r: httpx.Response(401, text="Invalid credentials"))
    with pytest.raises(RuntimeError, match="401: Invalid credentials"):
        DeepgramTranscriber("k", transport=transport).transcribe(b"wav")
