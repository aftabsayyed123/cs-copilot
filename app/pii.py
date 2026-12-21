"""Find and mask personal data before text goes to an AI model or into logs.

Each value becomes a numbered placeholder such as [EMAIL_1]. The mapping stays in our process, so the
model never sees the real value, and a draft written with placeholders can be filled back in afterwards.
"""
import re

PATTERNS = [
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")),
    ("CARD", re.compile(r"\b(?:\d[ -]?){13,19}\b")),
    ("IBAN", re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b")),
    ("AADHAAR", re.compile(r"\b\d{4} \d{4} \d{4}\b")),
    ("PHONE", re.compile(r"(?<!\w)(?:\+\d{1,3}[ -]?)?(?:\(?\d{2,5}\)?[ -]?){2,4}\d{3,5}(?!\w)")),
]


def luhn_ok(number: str) -> bool:
    digits = [int(d) for d in re.sub(r"\D", "", number)][::-1]
    if not 13 <= len(digits) <= 19:
        return False
    total = sum(d if i % 2 == 0 else (d * 2 - 9 if d * 2 > 9 else d * 2) for i, d in enumerate(digits))
    return total % 10 == 0


def mask(text: str) -> tuple[str, dict[str, str]]:
    mapping: dict[str, str] = {}
    counters: dict[str, int] = {}

    for kind, pattern in PATTERNS:
        def replace(match: re.Match) -> str:
            value = match.group(0)
            if kind == "CARD" and not luhn_ok(value):
                return value                       # long numbers that are not cards (order ids) stay
            if kind == "PHONE" and len(re.sub(r"\D", "", value)) < 8:
                return value                       # short numbers (prices, quantities) stay
            for placeholder, known in mapping.items():
                if known == value:
                    return placeholder
            counters[kind] = counters.get(kind, 0) + 1
            placeholder = f"[{kind}_{counters[kind]}]"
            mapping[placeholder] = value
            return placeholder
        text = pattern.sub(replace, text)
    return text, mapping


def unmask(text: str, mapping: dict[str, str]) -> str:
    for placeholder, value in mapping.items():
        text = text.replace(placeholder, value)
    return text


def contains_pii(text: str) -> bool:
    masked, mapping = mask(text)
    return bool(mapping)
