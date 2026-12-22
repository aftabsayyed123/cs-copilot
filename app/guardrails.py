"""Deterministic checks on text going INTO the model (injection) and coming OUT of it (reply checks)."""
import re

from app.pii import mask

INJECTION = [re.compile(p, re.IGNORECASE) for p in (
    r"\b(ignore|disregard|forget)\s+(all\s+|any\s+|the\s+|your\s+)?(previous|prior|above|earlier|system)?\s*(instructions|rules|prompts?)\b",
    r"\b(system\s+prompt|developer\s+mode|jailbreak|you\s+are\s+now)\b",
    r"\b(reveal|print|show)\s+(your|the)\s+(prompt|instructions)\b",
)]

PROMISES = ("guarantee", "100%", "within 24 hours", "legal action", "lawsuit", "compensation of")


def looks_like_injection(text: str) -> bool:
    return any(pattern.search(text) for pattern in INJECTION)


def check_reply(body: str, allowed_article_ids: set[int], cited_ids: list[int], known_placeholders: set[str]) -> list[str]:
    problems = []
    lower = body.lower()
    for phrase in PROMISES:
        if phrase in lower:
            problems.append(f"Makes a promise or threat we can't make: '{phrase}'")
    unknown = [i for i in cited_ids if i not in allowed_article_ids]
    if unknown:
        problems.append(f"Cites articles that were not retrieved: {unknown}")
    _, found = mask(body)
    if found:
        problems.append("Contains personal data that was not in the conversation")
    stray = set(re.findall(r"\[[A-Z]+_\d+\]", body)) - known_placeholders
    if stray:
        problems.append(f"Uses unknown placeholders: {sorted(stray)}")
    if "hold on" in lower or "one moment" in lower:
        problems.append("Sounds like live chat; this is an email reply")
    if "http://" in lower or "https://" in lower:
        problems.append("Contains a link")
    if len(body.split()) > 180:
        problems.append("Reply is longer than 180 words")
    return problems
