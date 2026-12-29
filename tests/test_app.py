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


def test_shorter_pause_emits_after_600ms_of_silence():
    seg = Segmenter(silence_ms=600, min_speech_ms=90, is_speech=lambda f: f[0] == 1)
    assert seg.feed(VOICE * 10 + QUIET * 19) == []
    assert len(seg.feed(QUIET)) == 1


def test_capture_waits_only_until_silence_deadline(monkeypatch):
    from types import SimpleNamespace
    from app import worker

    clock = SimpleNamespace(now=0.0)
    timeouts = []

    class Chunks:
        def get(self, timeout):
            timeouts.append(timeout)
            if len(timeouts) == 1:
                return VOICE * 10
            clock.now = 0.55 if len(timeouts) == 2 else clock.now + timeout
            raise worker.queue.Empty

    class Capture:
        rate = 16000
        channels = 1
        active = True
        chunks = Chunks()

        def __init__(self, device):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    class IdentityConverter:
        def __init__(self, rate, channels):
            pass

        def convert(self, chunk):
            return chunk

    monkeypatch.setattr(worker, "time", SimpleNamespace(monotonic=lambda: clock.now))
    monkeypatch.setattr(worker, "LoopbackCapture", Capture)
    monkeypatch.setattr(worker, "Converter", IdentityConverter)
    monkeypatch.setattr(
        worker, "Segmenter",
        lambda silence_ms: Segmenter(
            silence_ms=silence_ms, min_speech_ms=90, is_speech=lambda frame: frame[0] == 1
        ),
    )
    session = Session(None, None, {}, 600, [], ("", ""))
    session.event.connect(lambda s, kind, text: s.stop() if text.startswith("Captured") else None)
    session._capture()
    assert timeouts == pytest.approx([0.1, 0.1, 0.05])
    assert clock.now == pytest.approx(0.6)
    assert session._utterances.get_nowait().startswith(VOICE)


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


def test_capture_visibility_toggle_and_failure(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from app import ui

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(ui, "list_loopback_devices", lambda: [])
    monkeypatch.setattr(ui, "is_supported", lambda: True)
    calls = []

    def set_affinity(hwnd, checked):
        calls.append((hwnd, checked))
        return (False, "Could not update visibility") if not checked else (True, None)

    monkeypatch.setattr(ui, "set_exclude_from_capture", set_affinity)
    window = ui.MainWindow()
    window.hide_from_share.setChecked(True)
    assert calls[-1][1] is True
    assert window.hide_from_share.isChecked()
    window.hide_from_share.setChecked(False)
    assert calls[-1][1] is False
    assert window.hide_from_share.isChecked()
    assert window.status.text() == "Could not update visibility"
    monkeypatch.setattr(ui, "set_exclude_from_capture", lambda hwnd, checked: (True, None))
    window.hide_from_share.setChecked(False)
    assert not window.hide_from_share.isChecked()
    monkeypatch.setattr(ui, "set_exclude_from_capture", lambda hwnd, checked: (False, "Failed"))
    window.hide_from_share.setChecked(True)
    assert not window.hide_from_share.isChecked()
    assert window.status.text() == "Failed"
    window.close()
    assert app is not None


def test_capture_visibility_unsupported(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from app import ui

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(ui, "list_loopback_devices", lambda: [])
    monkeypatch.setattr(ui, "is_supported", lambda: False)
    window = ui.MainWindow()
    assert window.pause.value() == pytest.approx(0.6)
    assert not window.hide_from_share.isEnabled()
    window.close()
    assert app is not None


def test_capture_checkbox_checked_indicator_is_visible(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QCheckBox, QStyle, QStyleOptionButton
    from app.theme import STYLESHEET

    app = QApplication.instance() or QApplication([])
    checkbox = QCheckBox("Hide from screen share")
    checkbox.setStyleSheet(STYLESHEET)
    checkbox.setChecked(True)
    checkbox.show()
    app.processEvents()
    image = checkbox.grab().toImage()
    scale = image.devicePixelRatio()
    option = QStyleOptionButton()
    checkbox.initStyleOption(option)
    indicator = checkbox.style().subElementRect(QStyle.SE_CheckBoxIndicator, option, checkbox)
    colors = [
        image.pixelColor(round(x * scale), round(y * scale))
        for x in range(indicator.left() + 4, indicator.right() - 3)
        for y in range(indicator.top() + 4, indicator.bottom() - 3)
    ]
    assert any(color.red() > 230 and color.green() > 230 and color.blue() > 230 for color in colors)
    assert any(color.blue() > 180 and color.red() < 150 for color in colors)
    checkbox.close()


@pytest.mark.parametrize(("build", "supported"), [(19041, True), (18363, False)])
def test_capture_visibility_windows_version(monkeypatch, build, supported):
    from types import SimpleNamespace
    from app import window_affinity

    monkeypatch.setattr(window_affinity.sys, "platform", "win32")
    monkeypatch.setattr(
        window_affinity.sys, "getwindowsversion", lambda: SimpleNamespace(build=build), raising=False
    )
    assert window_affinity.is_supported() is supported
