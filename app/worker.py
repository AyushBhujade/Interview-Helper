"""Background pipeline: capture -> transcribe -> answer."""

import queue
import threading
import time

from PySide6.QtCore import QObject, Signal

from app.audio import LoopbackCapture
from app.deepgram_client import DeepgramTranscriber
from app.groq_client import GroqClient, build_messages
from app.preprocess import SAMPLE_RATE, Converter, Segmenter, pcm_to_wav


class Session(QObject):
    """One listening session. Events carry the session so stale ones can be ignored."""

    # session, kind ("status" | "heard" | "question" | "token" | "done" | "error" | "fatal"), text
    event = Signal(object, str, str)

    def __init__(
        self,
        transcriber: DeepgramTranscriber,
        client: GroqClient,
        device: dict,
        silence_ms: int,
        history: list,
        context: tuple[str, str],
    ):
        super().__init__()
        self.transcriber = transcriber
        self.client = client
        self.device = device
        self.silence_ms = silence_ms
        self.history = history
        self.context = context
        self._stop = threading.Event()
        self._utterances: queue.Queue[bytes] = queue.Queue()
        self._questions: queue.Queue[str] = queue.Queue()
        self._threads = [
            threading.Thread(target=target, daemon=True)
            for target in (self._capture, self._transcribe, self._answer)
        ]

    def start(self):
        for thread in self._threads:
            thread.start()

    def stop(self):
        self._stop.set()

    def close(self):
        """Stop and wait for the audio device to be released, for use at app exit."""
        self.stop()
        self._threads[0].join(timeout=2)

    def _emit(self, kind: str, text: str = ""):
        if not self._stop.is_set():
            self.event.emit(self, kind, text)

    def _capture(self):
        try:
            with LoopbackCapture(self.device) as capture:
                converter = Converter(capture.rate, capture.channels)
                segmenter = Segmenter(silence_ms=self.silence_ms)
                speaking = False
                last_audio = time.monotonic()
                while not self._stop.is_set():
                    timeout = 0.1
                    if segmenter.speaking:
                        remaining = self.silence_ms / 1000 - (time.monotonic() - last_audio)
                        timeout = min(timeout, max(0.0, remaining))
                    try:
                        chunk = capture.chunks.get(timeout=timeout)
                    except queue.Empty:
                        if not capture.active:
                            raise OSError("The audio stream stopped. Check the output device.")
                        # Loopback goes quiet by sending nothing at all.
                        if time.monotonic() - last_audio >= self.silence_ms / 1000:
                            done = segmenter.flush()
                        else:
                            continue
                    else:
                        last_audio = time.monotonic()
                        done = segmenter.feed(converter.convert(chunk))
                    for utterance in done:
                        seconds = len(utterance) / (SAMPLE_RATE * 2)
                        self._emit("status", f"Captured {seconds:.1f} s of speech, transcribing...")
                        self._utterances.put(utterance)
                    if segmenter.speaking != speaking:
                        speaking = segmenter.speaking
                        if speaking:
                            self._emit("status", "Hearing speech, waiting for a pause...")
        except Exception as exc:
            self._emit("fatal", f"Audio capture failed: {exc}")

    def _transcribe(self):
        while not self._stop.is_set():
            try:
                utterance = self._utterances.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                text = self.transcriber.transcribe(pcm_to_wav(utterance))
            except Exception as exc:
                self._emit("error", f"Transcription failed: {exc}")
                continue
            if text:
                self._emit("heard", text)
                self._questions.put(text)

    def _answer(self):
        while not self._stop.is_set():
            try:
                parts = [self._questions.get(timeout=0.1)]
            except queue.Empty:
                continue
            # Speech that arrived during the previous answer is handled as one question.
            while not self._questions.empty():
                parts.append(self._questions.get())
            question = " ".join(parts)
            self._emit("question", question)
            answer = ""
            messages = build_messages(question, self.history, *self.context)
            # Remember the question now, so a failed or stopped answer does not lose it.
            turn = len(self.history)
            self.history.append((question, answer))
            try:
                for token in self.client.stream_answer(messages):
                    if self._stop.is_set():
                        return
                    answer += token
                    self.history[turn] = (question, answer)
                    self._emit("token", token)
            except Exception as exc:
                self._emit("error", f"Answer failed: {exc}")
            else:
                self._emit("done")
