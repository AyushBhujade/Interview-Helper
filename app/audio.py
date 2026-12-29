"""System audio capture through WASAPI loopback (Windows only)."""

import queue

import pyaudiowpatch as pyaudio

CHUNK_MS = 30


def list_loopback_devices() -> list[dict]:
    """Return loopback devices, with the one for the default speakers first."""
    with pyaudio.PyAudio() as p:
        devices = list(p.get_loopback_device_info_generator())
        try:
            default = p.get_default_wasapi_loopback()["index"]
        except (OSError, LookupError):
            default = None
    return sorted(devices, key=lambda d: d["index"] != default)


class LoopbackCapture:
    """Pushes raw interleaved int16 chunks from an output device into `chunks`.

    WASAPI loopback delivers nothing while the device is silent.
    """

    def __init__(self, device: dict):
        self.rate = int(device["defaultSampleRate"])
        self.channels = int(device["maxInputChannels"])
        self._index = device["index"]
        self.chunks: queue.Queue[bytes] = queue.Queue()

    def __enter__(self):
        self._pa = pyaudio.PyAudio()
        try:
            self._stream = self._pa.open(
                format=pyaudio.paInt16,
                channels=self.channels,
                rate=self.rate,
                input=True,
                input_device_index=self._index,
                frames_per_buffer=self.rate * CHUNK_MS // 1000,
                stream_callback=self._on_audio,
            )
        except Exception:
            self._pa.terminate()
            raise
        return self

    def __exit__(self, *exc):
        try:
            self._stream.close()
        finally:
            self._pa.terminate()

    def _on_audio(self, data, frame_count, time_info, status):
        self.chunks.put(data)
        return None, pyaudio.paContinue

    @property
    def active(self) -> bool:
        return self._stream.is_active()
