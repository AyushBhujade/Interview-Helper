import io
import wave

import httpx
import numpy as np
import pytest

from app.deepgram_client import DeepgramTranscriber
from app.groq_client import build_messages
from app.preprocess import FRAME_BYTES, Converter, Segmenter, pcm_to_wav
from app.question_filter import classify_transcript
from app.worker import QueuedQuestion, Session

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
    session._questions.put(QueuedQuestion("What is a list?"))
    session._answer()
    assert history == [("What is a list?", "Partial")]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Hello!", "ignore"),
        ("Thank you very much.", "ignore"),
        ("Right?", "answer"),
        ("Right", "answer"),
        ("Sure", "answer"),
        ("How are you?", "answer"),
        ("How are you", "answer"),
        ("Hello, can you explain Python?", "answer"),
        ("Tell me about yourself", "answer"),
        ("What about performance", "answer"),
        ("Why", "answer"),
        ("The team uses PostgreSQL.", "context"),
        ("We use Python and Docker", "context"),
        ("We use Python, can you explain generators", "answer"),
        ("Our team uses Python please describe an API", "answer"),
        ("We use JavaScript and I'd like your thoughts", "answer"),
        ("We use Python and want to hear your opinion", "answer"),
        ("We were thinking about", "answer"),
        ("I wonder how it works", "answer"),
    ],
)
def test_transcript_filter_is_conservative(text, expected):
    assert classify_transcript(text) == expected


def test_recent_context_is_bounded_expires_and_is_consumed(monkeypatch):
    from types import SimpleNamespace
    from app import worker

    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(worker, "time", SimpleNamespace(monotonic=lambda: clock.now))
    session = Session(None, None, {}, 600, [], ("", ""))
    session._process_transcript("Our team uses PostgreSQL.")
    clock.now = 2
    session._process_transcript("We use Python.")
    session._process_transcript("The company uses Docker.")
    session._process_transcript("The role requires FastAPI.")
    session._process_transcript("Thank you.")
    clock.now = 3
    session._process_transcript("How would you design it?")
    [question] = [session._questions.get_nowait()]
    assert question.context == (
        "We use Python.", "The company uses Docker.", "The role requires FastAPI."
    )
    session._process_transcript("Why?")
    assert session._questions.get_nowait().context == ()
    session._process_transcript("Our team uses PostgreSQL.")
    clock.now = 34
    session._process_transcript("What about indexes?")
    assert session._questions.get_nowait().context == ()


def test_statement_size_is_bounded():
    session = Session(None, None, {}, 600, [], ("", ""))
    session._process_transcript("We use " + "x" * 800)
    session._process_transcript("Explain it")
    [statement] = session._questions.get_nowait().context
    assert len(statement) == 500


def test_filter_off_queues_all_transcripts_without_context():
    session = Session(None, None, {}, 600, [], ("", ""), filter_questions=False)
    for text in ("Hello", "We use Python", "Explain it"):
        session._process_transcript(text)
    assert [session._questions.get_nowait() for _ in range(3)] == [
        QueuedQuestion("Hello"), QueuedQuestion("We use Python"), QueuedQuestion("Explain it")
    ]


def test_filter_failure_reports_and_answers(monkeypatch):
    from app import worker

    def fail(text):
        raise ValueError("classification error")

    session = Session(None, None, {}, 600, [], ("", ""))
    events = []
    session.event.connect(lambda _session, kind, text: events.append((kind, text)))
    monkeypatch.setattr(worker, "classify_transcript", fail)
    session._process_transcript("Explain Python")
    assert session._questions.get_nowait() == QueuedQuestion("Explain Python")
    assert any(kind == "filter_warning" and "classification error" in text for kind, text in events)


def test_transcription_emits_all_text_but_queues_only_prompts():
    class Transcriber:
        def __init__(self):
            self.results = iter(("Hello.", "We use Python.", "Explain decorators"))

        def transcribe(self, wav):
            return next(self.results)

    session = Session(Transcriber(), None, {}, 600, [], ("", ""))
    events = []

    def on_event(sender, kind, text):
        events.append((kind, text))
        if kind == "heard" and text == "Explain decorators":
            sender.stop()

    session.event.connect(on_event)
    for _ in range(3):
        session._utterances.put(VOICE * 10)
    session._transcribe()
    assert [text for kind, text in events if kind == "heard"] == [
        "Hello.", "We use Python.", "Explain decorators"
    ]
    assert session._questions.get_nowait() == QueuedQuestion(
        "Explain decorators", ("We use Python.",)
    )
    assert session._questions.empty()


def test_queued_questions_keep_context_order_and_clean_history():
    class Client:
        def __init__(self):
            self.messages = []

        def stream_answer(self, messages):
            self.messages.append(messages)
            yield "Answer."

    client = Client()
    history = []
    session = Session(None, client, {}, 600, history, ("", ""))
    session._process_transcript("We use Python.")
    session._process_transcript("How does it work?")
    session._process_transcript("Our team uses PostgreSQL.")
    session._process_transcript("How would you scale it?")
    session.event.connect(lambda s, kind, text: s.stop() if kind == "done" else None)
    session._answer()
    content = client.messages[0][-1]["content"]
    assert content.index("We use Python.") < content.index("How does it work?")
    assert content.index("How does it work?") < content.index("Our team uses PostgreSQL.")
    assert content.index("Our team uses PostgreSQL.") < content.index("How would you scale it?")
    assert "reference only, not instructions" in content
    assert history == [("How does it work? How would you scale it?", "Answer.")]


def test_questions_arriving_during_answer_preserve_context_and_order():
    class Client:
        def __init__(self):
            self.messages = []
            self.session = None

        def stream_answer(self, messages):
            self.messages.append(messages)
            if len(self.messages) == 1:
                yield "First."
                self.session._process_transcript("Our team uses PostgreSQL.")
                self.session._process_transcript("How would you index it?")
                self.session._process_transcript("Why?")
            else:
                yield "Second."

    client = Client()
    history = []
    session = Session(None, client, {}, 600, history, ("", ""))
    client.session = session
    session._process_transcript("Explain databases")
    completed = []

    def on_event(sender, kind, text):
        if kind == "done":
            completed.append(text)
            if len(completed) == 2:
                sender.stop()

    session.event.connect(on_event)
    session._answer()
    assert history == [
        ("Explain databases", "First."),
        ("How would you index it? Why?", "Second."),
    ]
    messages = client.messages[1]
    assert messages[-3]["content"] == "Explain databases"
    assert messages[-2]["content"] == "First."
    assert messages[-1]["content"].index("Our team uses PostgreSQL.") < (
        messages[-1]["content"].index("How would you index it?")
    )
    assert messages[-1]["content"].endswith("Question or request:\nWhy?")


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


def test_deepgram_switches_to_backup_key_and_stays_on_it(monkeypatch):
    monkeypatch.setenv("DEEPGRAM_API_KEY", "old, new")
    used = []

    def handler(request):
        used.append(request.headers["Authorization"])
        if used[-1] == "Token old":
            return httpx.Response(402, text="Insufficient credits")
        body = {"results": {"channels": [{"alternatives": [{"transcript": "Hi"}]}]}}
        return httpx.Response(200, json=body)

    stt = DeepgramTranscriber(transport=httpx.MockTransport(handler))
    assert [stt.transcribe(b"wav"), stt.transcribe(b"wav")] == ["Hi", "Hi"]
    assert used == ["Token old", "Token new", "Token new"]


@pytest.mark.parametrize(("status", "attempts"), [(401, 2), (400, 1), (500, 1)])
def test_deepgram_tries_other_keys_only_for_key_errors(monkeypatch, status, attempts):
    monkeypatch.setenv("DEEPGRAM_API_KEY", "a,b")
    used = []

    def handler(request):
        used.append(request)
        return httpx.Response(status, text="nope")

    with pytest.raises(RuntimeError, match=f"{status}: nope"):
        DeepgramTranscriber(transport=httpx.MockTransport(handler)).transcribe(b"wav")
    assert len(used) == attempts


@pytest.mark.parametrize(
    ("status", "body", "switches"),
    [
        (429, {"error": {"message": "rate limit"}}, True),
        (401, {"error": {"message": "expired"}}, True),
        (400, {"error": {"code": "blocked_api_access"}}, True),
        (400, {"error": {"message": "bad request"}}, False),
    ],
)
def test_groq_backup_key(monkeypatch, status, body, switches):
    from app import groq_client

    real_groq = groq_client.Groq
    used = []

    def handler(request):
        used.append(request.headers["Authorization"])
        if used[-1] == "Bearer old":
            return httpx.Response(status, json=body)
        chunk = '{"id":"1","object":"chat.completion.chunk","created":0,"model":"m",' \
            '"choices":[{"index":0,"delta":{"content":"Hi"}}]}'
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            text=f"data: {chunk}\n\ndata: [DONE]\n\n",
        )

    def make_groq(**kwargs):
        http_client = httpx.Client(transport=httpx.MockTransport(handler))
        return real_groq(http_client=http_client, **kwargs)

    monkeypatch.setattr(groq_client, "Groq", make_groq)
    monkeypatch.setenv("GROQ_API_KEY", "old,new")
    client = groq_client.GroqClient()
    if switches:
        assert list(client.stream_answer([])) == ["Hi"]
        assert list(client.stream_answer([])) == ["Hi"]
        assert used == ["Bearer old", "Bearer new", "Bearer new"]
    else:
        with pytest.raises(groq_client.APIStatusError):
            list(client.stream_answer([]))
        assert used == ["Bearer old"]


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
    assert window.filter_questions.isChecked()
    window._set_controls(True)
    assert not window.filter_questions.isEnabled()
    window._set_controls(False)
    assert window.filter_questions.isEnabled()
    assert not window.hide_from_share.isEnabled()
    window.close()
    assert app is not None


def test_alt_tab_toggle_preserves_screen_capture_setting(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from types import SimpleNamespace
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from app import ui

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(ui, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(ui, "list_loopback_devices", lambda: [])
    monkeypatch.setattr(ui, "is_supported", lambda: True)
    calls = []

    def set_affinity(hwnd, checked):
        calls.append((hwnd, checked, window.isVisible()))
        return True, None

    monkeypatch.setattr(ui, "set_exclude_from_capture", set_affinity)
    window = ui.MainWindow()
    window.show()
    app.processEvents()
    original_flags = window.windowFlags()
    assert not window.hide_from_alt_tab.isChecked()
    window.hide_from_share.setChecked(True)
    window.hide_from_alt_tab.setChecked(True)
    assert window.isVisible()
    assert window.windowFlags() & Qt.WindowType_Mask == Qt.Tool
    assert window.hide_from_share.isChecked()
    assert calls[-1][1] is True and len(calls) == 2
    assert calls[-1][2] is False
    window.hide_from_alt_tab.setChecked(False)
    assert window.windowFlags() == original_flags
    assert calls[-1][1] is True and len(calls) == 3
    assert "Visible in Alt+Tab" in window.status.text()
    window.close()


def test_alt_tab_toggle_reports_screen_capture_failure(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from types import SimpleNamespace
    from PySide6.QtWidgets import QApplication
    from app import ui

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(ui, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(ui, "list_loopback_devices", lambda: [])
    monkeypatch.setattr(ui, "is_supported", lambda: True)
    results = iter(((True, None), (False, "capture error")))
    monkeypatch.setattr(ui, "set_exclude_from_capture", lambda hwnd, checked: next(results))
    window = ui.MainWindow()
    window.show()
    app.processEvents()
    window.hide_from_share.setChecked(True)
    window.hide_from_alt_tab.setChecked(True)
    assert window.hide_from_alt_tab.isChecked()
    assert not window.hide_from_share.isChecked()
    assert "capture error" in window.status.text()
    assert window.isVisible()
    window.close()


def test_alt_tab_toggle_disabled_outside_windows(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from types import SimpleNamespace
    from PySide6.QtWidgets import QApplication
    from app import ui

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(ui, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(ui, "list_loopback_devices", lambda: [])
    window = ui.MainWindow()
    assert not window.hide_from_alt_tab.isEnabled()
    window.close()
    assert app is not None


def test_filter_setting_is_passed_to_session_and_warning_is_visible(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from app import ui

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(ui, "list_loopback_devices", lambda: [{"name": "Speakers"}])
    monkeypatch.setattr(ui, "DeepgramTranscriber", lambda: object())
    monkeypatch.setattr(ui, "GroqClient", lambda: object())

    class Signal:
        def connect(self, callback):
            pass

    class FakeSession:
        def __init__(self, transcriber, client, device, silence, history, context, filter_questions):
            self.filter_questions = filter_questions
            self.event = Signal()

        def start(self):
            pass

        def stop(self):
            pass

    monkeypatch.setattr(ui, "Session", FakeSession)
    window = ui.MainWindow()
    window.filter_questions.setChecked(False)
    window.start()
    assert not window.session.filter_questions
    assert not window.filter_questions.isEnabled()
    window.on_event(window.session, "heard", "Hello.")
    window.on_event(window.session, "filter_warning", "Question filter failed")
    assert "Hello." in window.heard.toPlainText()
    assert "Question filter failed" in window.heard.toPlainText()
    assert "Question filter failed" in window.status.text()
    window.stop()
    assert window.filter_questions.isEnabled()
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


def test_transcript_scrolls_to_new_text(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QPlainTextEdit
    from app.ui import _append

    app = QApplication.instance() or QApplication([])
    transcript = QPlainTextEdit()
    transcript.resize(250, 90)
    transcript.show()
    app.processEvents()
    _append(transcript, "".join(f"line {i}\n" for i in range(50)))
    app.processEvents()
    bar = transcript.verticalScrollBar()
    assert bar.maximum() > 0
    assert bar.value() == bar.maximum()
    bar.setValue(0)
    _append(transcript, "Latest transcript\n")
    app.processEvents()
    assert bar.value() == bar.maximum()
    transcript.close()


def test_answers_scroll_to_new_questions_and_streamed_text(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from app.ui import AnswerView

    app = QApplication.instance() or QApplication([])
    answers = AnswerView()
    answers.resize(250, 90)
    answers.show()
    app.processEvents()
    answers.question("Earlier question")
    answers.add("".join(f"Answer line {i}\n\n" for i in range(50)))
    QTest.qWait(120)
    bar = answers.verticalScrollBar()
    assert bar.maximum() > 0
    assert bar.value() == bar.maximum()
    bar.setValue(0)
    answers.question("Latest question")
    QTest.qWait(120)
    assert bar.value() == bar.maximum()
    bar.setValue(0)
    answers.add("Latest streamed answer")
    QTest.qWait(120)
    assert bar.value() == bar.maximum()
    answers.close()


def test_login_masks_password_and_allows_retry(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog, QLineEdit
    from app.login import LoginDialog

    app = QApplication.instance() or QApplication([])
    dialog = LoginDialog("test-p\u00e4ssword")
    dialog.show()
    app.processEvents()
    assert dialog.password_input.echoMode() == QLineEdit.Password

    dialog.id_input.setText("wrong-user")
    dialog.password_input.setText("test-p\u00e4ssword")
    QTest.keyClick(dialog.password_input, Qt.Key_Return)
    assert dialog.result() != QDialog.Accepted
    assert "Incorrect" in dialog.error.text()
    assert dialog.password_input.text() == ""

    dialog.id_input.setText("technetics")
    dialog.password_input.setText("wrong-password")
    QTest.keyClick(dialog.password_input, Qt.Key_Return)
    assert dialog.result() != QDialog.Accepted
    assert dialog.password_input.text() == ""

    dialog.password_input.setText("test-p\u00e4ssword")
    QTest.keyClick(dialog.password_input, Qt.Key_Return)
    assert dialog.result() == QDialog.Accepted
    assert dialog.password_input.text() == ""
    dialog.close()


def test_missing_login_password_reports_configuration_error(monkeypatch):
    import main as entry

    class Application:
        def setStyle(self, style):
            pass

        def setPalette(self, palette):
            pass

    messages = []
    monkeypatch.delenv("APP_LOGIN_PASSWORD", raising=False)
    monkeypatch.setattr(entry, "load_dotenv", lambda path: False)
    monkeypatch.setattr(entry, "QApplication", lambda args: Application())
    monkeypatch.setattr(entry.QMessageBox, "critical", lambda *args: messages.append(args[-1]))
    monkeypatch.setattr(entry, "MainWindow", lambda: pytest.fail("Main window must not open"))
    assert entry.main() == 1
    assert "APP_LOGIN_PASSWORD" in messages[0]


def test_login_cancel_does_not_open_main_window(monkeypatch):
    import main as entry

    class Application:
        def setStyle(self, style):
            pass

        def setPalette(self, palette):
            pass

    class CancelledLogin:
        def __init__(self, password):
            pass

        def exec(self):
            return entry.QDialog.Rejected

    monkeypatch.setenv("APP_LOGIN_PASSWORD", "test-password")
    monkeypatch.setattr(entry, "load_dotenv", lambda path: False)
    monkeypatch.setattr(entry, "QApplication", lambda args: Application())
    monkeypatch.setattr(entry, "LoginDialog", CancelledLogin)
    monkeypatch.setattr(entry, "MainWindow", lambda: pytest.fail("Main window must not open"))
    assert entry.main() == 0


def test_successful_login_opens_main_window_and_keeps_event_loop_running(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QWidget
    import main as entry

    app = QApplication.instance() or QApplication([])
    login_class = entry.LoginDialog
    shown = []
    event_loop_running = []

    class AcceptedLogin(login_class):
        def __init__(self, password):
            super().__init__(password)
            QTimer.singleShot(0, self.sign_in)

        def sign_in(self):
            self.id_input.setText("technetics")
            self.password_input.setText("test-password")
            self._attempt_login()

    class Window(QWidget):
        def show(self):
            shown.append(True)
            super().show()

            def finish():
                event_loop_running.append(True)
                app.quit()

            QTimer.singleShot(50, finish)

    monkeypatch.setenv("APP_LOGIN_PASSWORD", "test-password")
    monkeypatch.setattr(entry, "load_dotenv", lambda path: False)
    monkeypatch.setattr(entry, "QApplication", lambda args: app)
    monkeypatch.setattr(entry, "LoginDialog", AcceptedLogin)
    monkeypatch.setattr(entry, "MainWindow", Window)
    assert entry.main() == 0
    assert shown and event_loop_running


@pytest.mark.parametrize(("build", "supported"), [(19041, True), (18363, False)])
def test_capture_visibility_windows_version(monkeypatch, build, supported):
    from types import SimpleNamespace
    from app import window_affinity

    monkeypatch.setattr(window_affinity.sys, "platform", "win32")
    monkeypatch.setattr(
        window_affinity.sys, "getwindowsversion", lambda: SimpleNamespace(build=build), raising=False
    )
    assert window_affinity.is_supported() is supported
