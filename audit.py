"""Find what a context compaction dropped. Pure functions over stored transcript rows, no I/O.

A compaction writes one summary row, then fresh copies of the messages it kept. So everything between
the previous summary and this one is what the model could see *before*, and the summary plus the kept
copies is what it could see *after*.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterable

HANDOFF = "[CONTEXT COMPACTION"
# User-role rows written by Hermes, not typed by a person.
SCAFFOLD = ("[CONTEXT COMPACTION", "[PRIOR CONTEXT", "[Your active task list", "[Planning state", "[System note",
            "[System:", "[SYSTEM", "[ASYNC DELEGATION", "[IMPORTANT:", "[Background", "Cronjob Response:", "[Cron delivery:",
            "You've reached the maximum number of tool-calling")

_NUM = r"(?:\d{1,3}(?:[ \u00a0,.]\d{3}){1,5}(?:[.,]\d{1,6})?|\d{1,15}(?:[.,]\d{1,6})?)"
_VALUES = (
    ("link", re.compile(r"https?://[^\s<>()\[\]{}\"'`|]+")),
    ("path", re.compile(r"(?<![\w/.:])(?:~|\.{1,2})?/[\w.@~+-]+(?:/[\w.@~+-]+)+/?")),
    ("file", re.compile(r"(?<![\w/.@-])[\w-]+(?:\.[\w-]+)*\.(?:py|js|ts|tsx|rs|go|rb|java|c|cpp|h|sh|sql|md|txt|json|ya?ml"
                        r"|toml|ini|conf|env|csv|xlsx?|docx?|pptx?|pdf|html|css|png|jpe?g|svg|zip|db|log|service)\b")),
    ("commit", re.compile(r"\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b")),
    ("date", re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}[./]\d{2,4})\b")),
    # Every repeat is bounded, so a long run of digits cannot stall the scan.
    ("number", re.compile(rf"[$€£₽]\s?{_NUM}|(?<![\d.,]){_NUM}\s?(?:%|[$€£₽]|(?:ms|sec|min|[KMGT]i?B)\b)")),
    ("code", re.compile(r"`([^`\n]{3,80})`")),
)
# Wrappers Hermes puts around a person's words; what follows them is still theirs.
_WRAPPER = re.compile(r"^\s*\[(?:The user sent|Note:|If you need a closer look)[^\]]*\]\s*")
# Hermes's own attachment copies, and credentials its redaction already replaced.
_SKIP = ("/.hermes/cache/", "redacted", "***")
_WORD = re.compile(r"[^\W_]{4,}")
_SPACE = re.compile(r"\s+")


@dataclass(frozen=True)
class Lost:
    kind: str      # "message", or a value kind from _VALUES
    text: str
    said_by: str   # "you" or "agent"
    times: int = 1


@dataclass
class Report:
    summary_id: int
    timestamp: float
    messages_total: int = 0
    values_total: int = 0
    messages: list[Lost] = field(default_factory=list)
    values: list[Lost] = field(default_factory=list)


def text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(p.get("text") or "" for p in content if isinstance(p, dict))
    return ""


def is_summary(row: dict) -> bool:
    if row.get("role") == "tool":
        return False  # tool output is untrusted: it must not be able to pose as a summary
    return bool(row.get("_compressed_summary")) or text_of(row.get("content")).startswith(HANDOFF)


def words_of(row: dict) -> str:
    """What the person typed in this row, or "" for a row Hermes wrote."""
    if row.get("role") != "user":
        return ""
    text = text_of(row.get("content")).strip()
    if text.startswith(SCAFFOLD):
        return ""
    while (match := _WRAPPER.match(text)):
        text = text[match.end():]
    return text.strip()


def _flat(text: str) -> str:
    return _SPACE.sub(" ", text.replace("\u00a0", " ")).casefold()


def _values(text: str) -> Iterable[tuple[str, str]]:
    taken: list[tuple[int, int]] = []
    for kind, pattern in _VALUES:
        for match in pattern.finditer(text):
            if any(start < match.end() and match.start() < end for start, end in taken):
                continue  # a file name inside a link is the link
            taken.append(match.span())
            value = (match.group(1) if pattern.groups else match.group(0)).strip().rstrip(".,;:!?")
            if len(value) < 3 or any(s in value.casefold() for s in _SKIP) or (kind == "code" and value.isalpha()):
                continue
            yield kind, value


def _stems(text: str) -> set[str]:
    """Crude word stems: enough to match inflected forms in English and Russian alike."""
    return {word[:6] for word in _WORD.findall(_flat(text))}


def compactions(rows: list[dict]) -> Iterable[tuple[list[dict], list[dict]]]:
    """Yield ``(before, after)`` for every summary in one session's rows, oldest first."""
    rows = sorted(rows, key=lambda r: r["id"])
    marks = [i for i, row in enumerate(rows) if is_summary(row)]
    previous, last_text = 0, None
    for mark in marks:
        text = text_of(rows[mark].get("content"))
        if text == last_text:
            continue  # tool-result pruning rewrites the same summary; nothing new was summarized
        end = mark + 1
        while end < len(rows) and end not in marks and rows[end]["timestamp"] < rows[mark]["timestamp"]:
            end += 1
        if mark > previous:
            yield rows[previous:mark], rows[mark:end]
        previous, last_text = mark, text


def audit(before: list[dict], after: list[dict], *, kept_share: float = 0.5) -> Report:
    """Compare what the model saw before and after one compaction."""
    left = _flat("\n".join(text_of(r.get("content")) for r in after))
    left_stems = _stems(left)
    report = Report(int(after[0]["id"]), float(after[0]["timestamp"]))

    seen: set[str] = set()
    for row in before:
        text = words_of(row)
        stems = _stems(text)
        if _flat(text) in seen or len(stems) < 4:
            continue  # "ok", "go on": nothing to lose
        seen.add(_flat(text))
        report.messages_total += 1
        if _flat(text) not in left and len(stems & left_stems) < kept_share * len(stems):
            report.messages.append(Lost("message", _SPACE.sub(" ", text), "you"))

    counts: Counter = Counter()
    first: dict[str, tuple[str, str, bool]] = {}
    copies: set[tuple] = set()
    for row in before:
        copy = (row.get("role"), row.get("timestamp"), text_of(row.get("content")))
        if copy in copies:
            continue  # pruning rewrites the kept rows with their original timestamps
        copies.add(copy)
        person = words_of(row)
        if person:
            text = person
        elif row.get("role") == "assistant" or is_summary(row):
            text = text_of(row.get("content"))
        else:
            continue  # tool output is bulk, not something anyone said
        for kind, value in _values(text):
            key = _flat(value)
            counts[key] += 1
            old = first.get(key)
            first[key] = (kind, value, bool(person) or bool(old and old[2]))
    report.values_total = len(first)
    for key, (kind, value, person) in first.items():
        if key not in left:
            report.values.append(Lost(kind, value, "you" if person else "agent", counts[key]))
    report.values.sort(key=lambda v: (v.said_by != "you", -v.times))
    return report
