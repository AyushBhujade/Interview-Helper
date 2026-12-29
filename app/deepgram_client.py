"""Deepgram speech-to-text."""

import os

import httpx

URL = "https://api.deepgram.com/v1/listen"


class DeepgramTranscriber:
    def __init__(self, api_key: str | None = None, transport: httpx.BaseTransport | None = None):
        key = api_key or os.environ["DEEPGRAM_API_KEY"]
        self._client = httpx.Client(
            headers={"Authorization": f"Token {key}"}, timeout=30, transport=transport
        )
        self.model = os.getenv("DEEPGRAM_MODEL", "nova-3")
        self.language = os.getenv("STT_LANGUAGE", "en")

    def transcribe(self, wav: bytes) -> str:
        response = self._client.post(
            URL,
            params={"model": self.model, "language": self.language, "smart_format": "true"},
            headers={"Content-Type": "audio/wav"},
            content=wav,
        )
        if response.is_error:
            raise RuntimeError(f"Deepgram {response.status_code}: {response.text}")
        return response.json()["results"]["channels"][0]["alternatives"][0]["transcript"].strip()
