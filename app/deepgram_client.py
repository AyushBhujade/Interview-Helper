"""Deepgram speech-to-text."""

import os

import httpx

from app.api_keys import KEY_ERROR_STATUSES, KeyRing, load_keys

URL = "https://api.deepgram.com/v1/listen"


class DeepgramTranscriber:
    def __init__(self, api_key: str | None = None, transport: httpx.BaseTransport | None = None):
        self._keys = KeyRing([api_key] if api_key else load_keys("DEEPGRAM_API_KEY"))
        self._client = httpx.Client(timeout=30, transport=transport)
        self.model = os.getenv("DEEPGRAM_MODEL", "nova-3")
        self.language = os.getenv("STT_LANGUAGE", "en")

    def transcribe(self, wav: bytes) -> str:
        for index, key, _ in self._keys.candidates():
            response = self._client.post(
                URL,
                params={"model": self.model, "language": self.language, "smart_format": "true"},
                headers={"Authorization": f"Token {key}", "Content-Type": "audio/wav"},
                content=wav,
            )
            if response.status_code not in KEY_ERROR_STATUSES:
                self._keys.keep(index)
                break
        if response.is_error:
            raise RuntimeError(f"Deepgram {response.status_code}: {response.text}")
        return response.json()["results"]["channels"][0]["alternatives"][0]["transcript"].strip()
