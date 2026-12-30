from __future__ import annotations

import re
from dataclasses import dataclass

JOURNAL_KINDS = ("knowledge", "ability", "skill")
JOURNAL_LABELS = {
    "knowledge": "Знание",
    "ability": "Умение",
    "skill": "Навык",
}
JOURNAL_ICONS = {
    "knowledge": "📚",
    "ability": "🛠",
    "skill": "🏆",
}
MAX_JOURNAL_ENTRY_LENGTH = 2000

_BULLET_RE = re.compile(r"^\s*(?:[-*•·]\s+|\d+[.)]\s+)")
_PREFIX_RE = re.compile(
    r"^\s*(?P<label>знани[ея]|умени[ея]|навык[а-яё]*)(?=\s|[:—–-]|$)"
    r"\s*(?:[:—–-]\s*)?(?P<text>.*)$",
    re.IGNORECASE,
)
_LABEL_TO_KIND = {
    "знани": "knowledge",
    "умени": "ability",
    "навык": "skill",
}


@dataclass(slots=True)
class JournalDraft:
    kind: str
    text: str


@dataclass(slots=True)
class JournalParseResult:
    entries: list[JournalDraft]
    error: str | None = None


def _kind_for_label(label: str) -> str:
    normalized = label.lower().replace("ё", "е")
    for prefix, kind in _LABEL_TO_KIND.items():
        if normalized.startswith(prefix):
            return kind
    return "knowledge"


def parse_journal_text(text: str) -> JournalParseResult:
    """Разобрать записи вида «Знание: ...», «Умение: ...», «Навык: ...».

    Строки без префикса продолжают текущую категорию, а если категории ещё
    не было — считаются знанием.
    """
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return JournalParseResult([], "пустая запись.")

    entries: list[JournalDraft] = []
    current_kind: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        nonlocal buffer
        if not buffer:
            return
        content = " ".join(part for part in buffer if part).strip()
        if not content:
            return
        if len(content) > MAX_JOURNAL_ENTRY_LENGTH:
            content = content[: MAX_JOURNAL_ENTRY_LENGTH - 1].rstrip() + "…"
        entries.append(JournalDraft(current_kind or "knowledge", content))
        buffer = []

    for raw_line in lines:
        line = _BULLET_RE.sub("", raw_line.strip(), count=1)
        match = _PREFIX_RE.match(line)
        if match:
            flush()
            current_kind = _kind_for_label(match.group("label"))
            tail = match.group("text").strip()
            if tail:
                buffer.append(tail)
        else:
            if current_kind is None:
                current_kind = "knowledge"
            buffer.append(line.strip())

    flush()
    if not entries:
        return JournalParseResult([], "не нашёл текста для записи.")
    return JournalParseResult(entries)
