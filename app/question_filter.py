"""Conservative local classification of transcribed speech."""

import re
from typing import Literal

TranscriptKind = Literal["answer", "context", "ignore"]

_FILLERS = frozenset(
    {
        "hi", "hello", "hey", "hey there", "good morning", "good afternoon", "good evening",
        "welcome", "nice to meet you", "thank you", "thanks", "thank you very much",
        "okay", "ok", "all right", "alright", "yeah", "yep", "nope",
        "uh", "um", "hmm", "mhm", "mm hmm", "sounds good", "great", "excellent", "perfect",
        "i see", "goodbye", "bye",
    }
)
_CONTEXT = re.compile(
    r"(?:we|our team|our company|our organization|the team|the company|the role|this role) "
    r"(?:use|uses|using|work with|works with|require|requires|is using) "
    r"[\w][\w\s.+/#,'&-]*",
    re.IGNORECASE,
)
_REQUEST_WORDS = re.compile(
    r"\b(?:what|why|how|where|when|who|which|whose|whether|can|could|would|should|"
    r"please|tell|explain|describe|discuss|compare|give|show|suggest|design|implement|"
    r"consider|imagine|walk|elaborate|clarify|solve|write|ask|talk|help|share|"
    r"outline|provide|identify|assume|suppose|propose|optimize|debug|build|create|analy[sz]e|"
    r"you|your|i|me|my|want|like|thoughts?|feedback|opinion)\b",
    re.IGNORECASE,
)


def classify_transcript(text: str) -> TranscriptKind:
    """Skip only clear fillers or narrowly recognized factual context."""
    normalized = " ".join(text.casefold().split()).strip(" .!,")
    if normalized in _FILLERS:
        return "ignore"
    if "?" not in normalized and not _REQUEST_WORDS.search(normalized):
        if _CONTEXT.fullmatch(normalized):
            return "context"
    return "answer"
