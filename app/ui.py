"""Main window."""

import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Slot
from PySide6.QtGui import QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.audio import list_loopback_devices
from app.context import load_document
from app.deepgram_client import DeepgramTranscriber
from app.groq_client import MAX_CONTEXT_CHARS, GroqClient
from app.theme import STYLESHEET, light_palette
from app.window_affinity import is_supported, set_exclude_from_capture
from app.worker import Session


def _append(box: QPlainTextEdit, text: str):
    bar = box.verticalScrollBar()
    cursor = QTextCursor(box.document())
    cursor.movePosition(QTextCursor.End)
    cursor.insertText(text)
    bar.setValue(bar.maximum())


def _label(text: str, name: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName(name)
    return label


def _card(title: str, body: QWidget, *actions: QWidget) -> QFrame:
    card = QFrame()
    card.setObjectName("card")
    header = QHBoxLayout()
    header.addWidget(_label(title, "cardTitle"))
    header.addStretch(1)
    for action in actions:
        header.addWidget(action)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(16, 12, 16, 14)
    layout.addLayout(header)
    layout.addWidget(body, 1)
    return card


def _restyle(widget: QWidget, listening: bool):
    widget.setProperty("listening", listening)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class AnswerView(QTextBrowser):
    """Renders streamed Markdown answers."""

    def __init__(self):
        super().__init__()
        self.setOpenLinks(False)
        self.setPlaceholderText("Suggested answers appear here.")
        self.markdown = ""
        self._answering = False
        # Tokens arrive far faster than it is worth re-rendering.
        self._timer = QTimer(self, singleShot=True, interval=80)
        self._timer.timeout.connect(self.render_now)

    def add(self, text: str):
        self.markdown += text
        if not self._timer.isActive():
            self._timer.start()

    def question(self, text: str):
        self.end_answer()
        self._answering = True
        self.add(f"#### Q: {' '.join(text.split())}\n\n")

    def end_answer(self):
        if not self._answering:
            return
        self._answering = False
        # An interrupted answer can leave a code block open.
        fence = "\n```" if self.markdown.count("```") % 2 else ""
        self.add(f"{fence}\n\n---\n\n")

    def reset(self):
        self.markdown = ""
        self._answering = False
        self.clear()

    def render_now(self):
        self._timer.stop()
        bar = self.verticalScrollBar()
        self.document().setMarkdown(
            self.markdown,
            QTextDocument.MarkdownDialectGitHub | QTextDocument.MarkdownNoHTML,
        )
        bar.setValue(bar.maximum())


class ContextEditor(QWidget):
    def __init__(self, placeholder: str):
        super().__init__()
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText(placeholder)
        self.text.textChanged.connect(self._describe)
        load = QPushButton("Upload PDF or file...")
        load.clicked.connect(self._load)
        remove = QPushButton("Remove")
        remove.clicked.connect(self.text.clear)
        self.status = _label("", "hint")
        self.status.setWordWrap(True)
        self._source = ""
        row = QHBoxLayout()
        row.addWidget(load)
        row.addWidget(remove)
        row.addWidget(self.status, 1)
        card = QFrame()
        card.setObjectName("card")
        inner = QVBoxLayout(card)
        inner.setContentsMargins(16, 14, 16, 14)
        inner.addWidget(self.text)
        inner.addLayout(row)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.addWidget(card)

    def _describe(self):
        length = len(self.text.toPlainText().strip())
        if not length:
            self._source = ""
            self.status.setText("")
            return
        note = f"{self._source or 'Text'}: {length:,} characters"
        if length > MAX_CONTEXT_CHARS:
            note += f" (only the first {MAX_CONTEXT_CHARS:,} are used)"
        self.status.setText(note)

    def _load(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open document", "", "Documents (*.pdf *.docx *.txt *.md)"
        )
        if path:
            self.load_file(path)

    def load_file(self, path: str):
        try:
            content = load_document(path)
        except Exception as exc:
            self.status.setText(f"Could not read file: {exc}")
            return
        if not content:
            self.status.setText(
                "No text found. A scanned PDF has no readable text, so paste the text instead."
            )
            return
        self._source = Path(path).name
        self.text.setPlainText(content)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Interview Practice Assistant")
        self.resize(1080, 720)
        self.setMinimumSize(860, 560)
        QApplication.instance().setStyle("Fusion")
        QApplication.instance().setPalette(light_palette())
        self.setStyleSheet(STYLESHEET)
        self.session: Session | None = None
        self.history: list[tuple[str, str]] = []

        self.devices = QComboBox()
        self.devices.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.devices.setMinimumContentsLength(12)
        self.devices.currentTextChanged.connect(self.devices.setToolTip)
        self.refresh = QPushButton("Refresh devices")
        self.refresh.clicked.connect(self.load_devices)
        self.pause = QDoubleSpinBox()
        self.pause.setRange(0.5, 5.0)
        self.pause.setSingleStep(0.1)
        self.pause.setValue(0.6)
        self.pause.setSuffix(" s")
        self.pause.setToolTip(
            "Wait this long after speech before transcribing. Increase it if questions are cut off."
        )
        self.toggle = QPushButton("Start listening")
        self.toggle.setObjectName("primary")
        self.toggle.setCursor(Qt.PointingHandCursor)
        self.toggle.clicked.connect(self.toggle_listening)
        clear = QPushButton("Clear conversation")
        clear.setToolTip("Also erases the memory used for follow-up questions")
        clear.clicked.connect(self.clear)
        self.filter_questions = QCheckBox("Filter non-questions")
        self.filter_questions.setChecked(True)
        self.filter_questions.setToolTip(
            "Skip clear greetings and some statements. Unclear speech is answered; "
            "recent statements may be sent as context."
        )
        self.hide_from_share = QCheckBox("Hide from screen share")
        self.hide_from_share.setToolTip(
            "Exclude this window from supported screen captures. "
            "Requires Windows 10 version 2004 or later; verify with your sharing app."
        )
        self.hide_from_share.setEnabled(is_supported())
        self.hide_from_share.toggled.connect(self._on_hide_from_share_toggled)
        self.hide_from_alt_tab = QCheckBox("Hide from Alt+Tab")
        self.hide_from_alt_tab.setToolTip(
            "Also removes the taskbar button. If minimized, the window may be difficult to restore."
        )
        self.hide_from_alt_tab.setEnabled(sys.platform == "win32")
        self.hide_from_alt_tab.toggled.connect(self._on_hide_from_alt_tab_toggled)
        self.status = _label("", "hint")
        self.status.setWordWrap(True)
        self.pill = _label("Idle", "pill")

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(270)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(16, 18, 16, 18)
        side.setSpacing(8)
        side.addWidget(_label("AUDIO OUTPUT", "section"))
        side.addWidget(self.devices)
        side.addWidget(self.refresh)
        side.addSpacing(14)
        side.addWidget(_label("ANSWER AFTER A PAUSE OF", "section"))
        side.addWidget(self.pause)
        side.addSpacing(14)
        side.addWidget(self.toggle)
        side.addWidget(clear)
        side.addWidget(self.filter_questions)
        side.addWidget(self.hide_from_share)
        side.addWidget(self.hide_from_alt_tab)
        side.addStretch(1)
        side.addWidget(_label("STATUS", "section"))
        side.addWidget(self.status)

        self.heard = QPlainTextEdit(readOnly=True)
        self.heard.setPlaceholderText("Transcript of the system audio appears here.")
        self.answers = AnswerView()
        copy = QPushButton("Copy all")
        copy.clicked.connect(
            lambda: QApplication.clipboard().setText(self.answers.markdown)
        )
        chat = QSplitter(Qt.Vertical)
        chat.setHandleWidth(10)
        chat.setChildrenCollapsible(False)
        chat.addWidget(_card("Transcript", self.heard))
        chat.addWidget(_card("Suggested answers", self.answers, copy))
        chat.setSizes([180, 420])
        practice = QWidget()
        practice_layout = QVBoxLayout(practice)
        practice_layout.setContentsMargins(0, 8, 0, 0)
        practice_layout.addWidget(chat)

        self.resume = ContextEditor(
            "Optional: upload your resume (PDF) or paste it here. It is sent to Groq."
        )
        self.job = ContextEditor(
            "Optional: upload the job description (PDF) or paste the text here. It is sent to Groq."
        )
        tabs = QTabWidget()
        tabs.addTab(practice, "Practice")
        tabs.addTab(self.resume, "Resume (optional)")
        tabs.addTab(self.job, "Job description (optional)")

        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(_label("Interview Practice Assistant", "title"))
        titles.addWidget(
            _label("Live transcription and suggested answers for mock interviews", "subtitle")
        )
        header = QHBoxLayout()
        header.addLayout(titles)
        header.addStretch(1)
        header.addWidget(self.pill, 0, Qt.AlignVCenter)

        body = QHBoxLayout()
        body.setSpacing(14)
        body.addWidget(sidebar)
        body.addWidget(tabs, 1)

        root = QWidget()
        root.setObjectName("root")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(18, 14, 18, 18)
        layout.setSpacing(12)
        layout.addLayout(header)
        layout.addLayout(body, 1)
        self.setCentralWidget(root)

        self.load_devices()

    def load_devices(self):
        self.devices.clear()
        try:
            for device in list_loopback_devices():
                self.devices.addItem(device["name"], device)
        except Exception as exc:
            self._set_status(f"Could not list audio devices: {exc}")
            return
        self._set_status("Ready" if self.devices.count() else "No loopback device found.")

    def _set_status(self, text: str, listening: bool = False):
        self.status.setText(text)
        self.pill.setText("● Listening" if listening else "Idle")
        _restyle(self.pill, listening)

    def toggle_listening(self):
        if self.session:
            self.stop()
        else:
            self.start()

    def start(self):
        device = self.devices.currentData()
        if device is None:
            self._set_status("Select an audio output device first.")
            return
        try:
            transcriber = DeepgramTranscriber()
            client = GroqClient()
        except KeyError as exc:
            self._set_status(f"Set {exc.args[0]} in the .env file, then restart the app.")
            return
        self.session = Session(
            transcriber,
            client,
            device,
            int(self.pause.value() * 1000),
            self.history,
            (self.resume.text.toPlainText(), self.job.text.toPlainText()),
            self.filter_questions.isChecked(),
        )
        self.session.event.connect(self.on_event)
        self.session.start()
        self._set_controls(listening=True)
        self._set_status(
            "Listening: audio is sent to Deepgram, prompts to Groq", listening=True
        )

    def stop(self, message: str = "Stopped"):
        if self.session:
            self.session.stop()
            self.session = None
        self.answers.end_answer()
        self._set_controls(listening=False)
        self._set_status(message)

    def _set_controls(self, listening: bool):
        self.toggle.setText("Stop listening" if listening else "Start listening")
        _restyle(self.toggle, listening)
        for widget in (
            self.devices, self.refresh, self.pause, self.resume, self.job, self.filter_questions
        ):
            widget.setEnabled(not listening)

    def _on_hide_from_share_toggled(self, checked: bool):
        ok, error = set_exclude_from_capture(int(self.winId()), checked)
        if not ok:
            self.hide_from_share.blockSignals(True)
            self.hide_from_share.setChecked(not checked)
            self.hide_from_share.blockSignals(False)
            self._set_status(error or "Could not change capture visibility", self.session is not None)
            return
        message = "Excluded from supported screen captures" if checked else "Visible in screen capture"
        self._set_status(message, self.session is not None)

    def _on_hide_from_alt_tab_toggled(self, checked: bool):
        self.setWindowFlag(Qt.Tool, checked)
        capture_error = None
        if self.hide_from_share.isChecked():
            ok, error = set_exclude_from_capture(int(self.winId()), True)
            if not ok:
                self.hide_from_share.blockSignals(True)
                self.hide_from_share.setChecked(False)
                self.hide_from_share.blockSignals(False)
                capture_error = error or "unknown error"
        self.show()
        self.raise_()
        self.activateWindow()
        if capture_error:
            self._set_status(
                f"Screen capture exclusion could not be reapplied: {capture_error}",
                self.session is not None,
            )
            return
        message = "Hidden from Alt+Tab and taskbar" if checked else "Visible in Alt+Tab and taskbar"
        self._set_status(message, self.session is not None)

    def clear(self):
        listening = self.session is not None
        if listening:
            self.stop()
        self.history = []
        self.heard.clear()
        self.answers.reset()
        if listening:
            self.start()

    @Slot(object, str, str)
    def on_event(self, session: Session, kind: str, text: str):
        if session is not self.session:
            return
        if kind == "status":
            self._set_status(text, listening=True)
        elif kind == "heard":
            _append(self.heard, f"{text}\n")
            self._set_status("Listening", listening=True)
        elif kind == "filter_warning":
            _append(self.heard, f"[{text}]\n")
            self._set_status(text, listening=True)
        elif kind == "question":
            self.answers.question(text)
        elif kind == "token":
            self.answers.add(text)
        elif kind == "done":
            self.answers.end_answer()
        elif kind == "error":
            # Transcription errors can arrive while an answer is still streaming.
            if text.startswith("Answer failed"):
                self.answers.end_answer()
                self.answers.add(f"> {' '.join(text.split())}\n\n")
            self._set_status(text, listening=True)
        elif kind == "fatal":
            self.stop(text)

    def closeEvent(self, event):
        if self.session:
            self.session.close()
        super().closeEvent(event)
