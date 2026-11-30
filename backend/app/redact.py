"""PII redaction: personal data is removed from tool output BEFORE it is sent to the LLM.

Why: the model provider is a third party. Client data (emails, phone numbers, card numbers,
government IDs, names) should not leave the system unless it is truly needed for the task.

  * free text   -> regex redaction  ([EMAIL], [PHONE], [CARD], [ID_NUMBER], [PAN])
  * customer names -> stable pseudonyms (Customer-3fa9c1): the same person always gets the
                      same pseudonym, so the agent can still spot repeat complainers, but the real
                      name never leaves the server.

Honest limits: regexes catch structured identifiers, not every possible name or address in free
text. For stricter needs add a local NER model (e.g. Presidio / an Ollama model) in `redact_text`.
"""
from __future__ import annotations

import hashlib
import re
from collections import Counter

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_AADHAAR = re.compile(r"(?<!\d)(?<!\d[ -])\d{4}[ -]?\d{4}[ -]?\d{4}(?![ -]?\d)")
_PHONE_IN = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")
_PHONE_INTL = re.compile(r"\+\d{1,3}[\s-]?\d[\d\s-]{7,12}\d")


def _luhn(number: str) -> bool:
    digits = [int(c) for c in number if c.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d = d * 2 - 9 if d * 2 > 9 else d * 2
        total += d
    return total % 10 == 0


def redact_text(text: str) -> tuple[str, Counter]:
    counts: Counter = Counter()

    def sub(pattern, label, s, check=None):
        def repl(m):
            if check and not check(m.group(0)):
                return m.group(0)
            counts[label] += 1
            return f"[{label}]"
        return pattern.sub(repl, s)

    text = sub(_EMAIL, "EMAIL", text)
    text = sub(_PAN, "PAN", text)
    text = sub(_CARD, "CARD", text, check=_luhn)  # Luhn check avoids hiding order numbers
    text = sub(_PHONE_IN, "PHONE", text)
    text = sub(_PHONE_INTL, "PHONE", text)
    text = sub(_AADHAAR, "ID_NUMBER", text)
    return text, counts


def pseudonym(name: str, salt: str = "agentflow") -> str:
    return "Customer-" + hashlib.sha256(f"{salt}:{name.strip().lower()}".encode()).hexdigest()[:6]
