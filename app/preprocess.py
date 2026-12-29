"""Downmix, resample and split audio into spoken utterances."""

import io
import wave
from collections import deque

import numpy as np
import soxr
import webrtcvad

SAMPLE_RATE = 16000
FRAME_MS = 30
FRAME_BYTES = SAMPLE_RATE * FRAME_MS // 1000 * 2


class Converter:
    """Streaming conversion of interleaved int16 audio to 16 kHz mono."""

    def __init__(self, rate: int, channels: int):
        self.channels = channels
        self._resampler = soxr.ResampleStream(rate, SAMPLE_RATE, 1, dtype="int16")

    def convert(self, data: bytes) -> bytes:
        samples = np.frombuffer(data, dtype=np.int16).reshape(-1, self.channels)
        if self.channels > 1:
            samples = samples.astype(np.int32).mean(axis=1).astype(np.int16)
        else:
            samples = samples[:, 0]
        return self._resampler.resample_chunk(samples).tobytes()


class Segmenter:
    """Groups voiced frames into utterances separated by pauses."""

    def __init__(
        self,
        silence_ms: int = 1200,
        min_speech_ms: int = 300,
        max_ms: int = 30000,
        is_speech=None,
    ):
        if is_speech is None:
            vad = webrtcvad.Vad(2)
            is_speech = lambda frame: vad.is_speech(frame, SAMPLE_RATE)
        self._is_speech = is_speech
        self._silence_frames = silence_ms // FRAME_MS
        self._min_voiced = min_speech_ms // FRAME_MS
        self._max_frames = max_ms // FRAME_MS
        self._preroll: deque[bytes] = deque(maxlen=10)
        self._buffer = b""
        self._reset()

    def _reset(self):
        self._frames: list[bytes] = []
        self._voiced = 0
        self._silent = 0

    @property
    def speaking(self) -> bool:
        return bool(self._frames)

    def feed(self, pcm: bytes) -> list[bytes]:
        """Add 16 kHz mono PCM and return any utterances that just finished."""
        self._buffer += pcm
        done = []
        while len(self._buffer) >= FRAME_BYTES:
            frame, self._buffer = self._buffer[:FRAME_BYTES], self._buffer[FRAME_BYTES:]
            voiced = self._is_speech(frame)
            if not self._frames:
                self._preroll.append(frame)
                if not voiced:
                    continue
                self._frames = list(self._preroll)
                self._preroll.clear()
            else:
                self._frames.append(frame)
            self._voiced += voiced
            self._silent = 0 if voiced else self._silent + 1
            if self._silent >= self._silence_frames or len(self._frames) >= self._max_frames:
                done.extend(self.flush())
        return done

    def flush(self) -> list[bytes]:
        """End the current utterance, dropping it if it is only a brief noise."""
        utterance = b"".join(self._frames) if self._voiced >= self._min_voiced else b""
        self._reset()
        return [utterance] if utterance else []


def pcm_to_wav(pcm: bytes) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm)
    return out.getvalue()
