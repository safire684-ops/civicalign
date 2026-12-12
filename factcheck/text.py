"""Turning official pages into plain text, finding a quote in them, and naming an AI-written claim.

Quotes are matched after the same small clean-up on both sides: HTML removed, the Government Publishing Office's
``double quotes'' and curly quotes made straight, dashes made plain, and runs of spaces and line breaks made one
space. If that exact match fails, a loose match ignores spacing, quotation marks, dash style and capitals, but
still needs every word, number and other mark in order: a quote with a changed or missing word is not found.
"""
from __future__ import annotations

import hashlib
import difflib
import html
import json
import re
import unicodedata

_TAGS = re.compile(r"<(script|style)\b.*?</\1>|<[^>]+>", re.S | re.I)
_SPACE = re.compile(r"\s+")
_SWAPS = (("``", '"'), ("''", '"'), ("“", '"'), ("”", '"'), ("‘", "'"), ("’", "'"),
          ("—", "-"), ("–", "-"), ("‑", "-"), (" ", " "), (" ", " "), ("…", "..."))


_MARKERS = re.compile(r"\[\[Page [^\]]*\]\]|\\\d+\\")   # GPO page markers [[Page 15046]] and footnote marks \372\


def plain(raw: str) -> str:
    """An official page as plain text, one space between words, without the printer's page and footnote markers."""
    return normal(_MARKERS.sub(" ", html.unescape(_TAGS.sub(" ", raw))))


def normal(s: str) -> str:
    for a, b in _SWAPS:
        s = s.replace(a, b)
    return _SPACE.sub(" ", s).strip()


class Text:
    """An official text, plain, with a loose copy for matching that keeps only letters and digits, in lower case.
    A quote matches loosely only if every letter and digit of it is there in the same order: spacing, punctuation,
    quotation marks, dash style and capitals may differ, words and numbers may not."""

    def __init__(self, raw_or_plain: str, is_plain: bool = True):
        self.plain = raw_or_plain if is_plain else plain(raw_or_plain)
        chars, where = [], []
        for i, ch in enumerate(self.plain):
            if ch.isalnum():
                for low in ch.lower():
                    chars.append(low)
                    where.append(i)
        self.loose, self.where = "".join(chars), where

    def __contains__(self, quote: str) -> bool:
        return self.find(quote)[0] is not None

    def find(self, quote: str) -> tuple[int | None, str]:
        """(where the quote starts in the plain text, how it matched): "exact", "loose" (only spacing, punctuation,
        quotation marks, dash style or capitals differ) or "missing". "..." or "|" in a quote separates pieces that
        must appear in that order."""
        pieces = [p.strip() for p in re.split(r"\.\.\.|\|", normal(quote)) if p.strip()]
        if not pieces:
            return None, "missing"
        at = _in_order(pieces, self.plain)
        if at is not None:
            return at, "exact"
        pieces = [loose(p) for p in pieces if loose(p)]
        at = _in_order(pieces, self.loose) if pieces else None
        if at is not None:
            return self.where[at], "loose"
        return None, "missing"

    def anchor(self, quote: str, words: int = 6) -> int | None:
        """For a quote that doesn't match: where (in plain text) the official passage that shares the most runs of
        `words` words with it starts, so the closest wording can be shown. None if no run is found anywhere."""
        tokens = [t for t in (loose(w) for w in normal(quote).replace("|", " ").replace("...", " ").split()) if t]
        starts = []                       # each hit implies where the passage would start, in loose coordinates
        for size in (words, 4, 3):        # shorter runs for short quotes
            for i in range(0, max(1, len(tokens) - size + 1), max(1, size // 2)):
                run, before = "".join(tokens[i:i + size]), len("".join(tokens[:i]))
                at = self.loose.find(run) if len(run) >= 8 else -1
                while at >= 0:
                    starts.append(at - before)
                    at = self.loose.find(run, at + 1)
            if starts:
                break
        if not starts:
            return None
        want = loose(quote)
        score = {s0: sum(1 for x in starts if abs(x - s0) <= 300) for s0 in set(starts)}
        picked = []
        for s0 in sorted(score, key=lambda x: (-score[x], x)):
            if all(abs(s0 - q) > 50 for q in picked):
                picked.append(s0)
            if len(picked) == 12:
                break
        def likeness(s0: int) -> float:
            s0 = max(0, s0)
            return difflib.SequenceMatcher(a=want, b=self.loose[s0:s0 + len(want) + 50], autojunk=False).ratio()
        best = max(picked, key=likeness)
        return self.where[min(max(0, best), len(self.where) - 1)]

    def differences(self, quote: str, at: int, limit: int = 6) -> list[str]:
        """Word by word, how the quote differs from the official passage starting near `at` (plain text)."""
        ours = normal(quote).replace("|", " ").split()
        theirs = self.plain[max(0, at - 200):at + len(normal(quote)) * 2 + 200].split()
        a, b = [loose(w) for w in ours], [loose(w) for w in theirs]
        out = []
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
            if tag == "equal" or (tag == "insert" and (i1 == 0 or i1 == len(a))):
                continue                  # official words before or after the quoted stretch
            mine, off = " ".join(ours[i1:i2]), " ".join(theirs[j1:j2])
            if loose(mine) == loose(off):
                continue
            out.append(f"quote has \"{mine}\" where the official text has \"{off}\"" if mine and off else
                       f"quote adds \"{mine}\"" if mine else f"quote leaves out \"{off}\"")
            if len(out) >= limit:
                break
        return out


def loose(s: str) -> str:
    """Letters and digits only, lower case, accents removed."""
    return "".join(ch for ch in unicodedata.normalize("NFKD", normal(s).lower()) if ch.isalnum())


def _in_order(pieces: list[str], text: str) -> int | None:
    start = pos = text.find(pieces[0]) if pieces[0] else -1
    if start < 0:
        return None
    pos += len(pieces[0])
    for p in pieces[1:]:
        nxt = text.find(p, pos)
        if nxt < 0:
            return None
        pos = nxt + len(p)
    return start


def find_quote(quote: str, source_text: str) -> int | None:
    """Where the quote starts in the plain source text (exact or loose match), or None."""
    return Text(source_text).find(quote)[0]


def excerpt(source_text: str, at: int, length: int, around: int = 1500) -> str:
    return source_text[max(0, at - around):at + length + around]


def claim_key(bill_id: str, claim: str, quote: str | None, source: str | None) -> str:
    """The fixed name of one AI-written claim: any change to its bill, wording, quote or source makes a new claim.

    The website's build computes the same key on its own (src/civicalign/factcheck_gate.py) to decide what may be
    shown; a test in each code base pins this example so the two can't drift apart:
    claim_key("s1", "A claim.", "A quote.", "bill") == "2b579058bd7c76c894fe1aa5f1aa5f84ea091a2104a2d02d46b9f2c4638dfc1b"."""
    return hashlib.sha256(json.dumps([bill_id, claim, quote, source], ensure_ascii=False).encode()).hexdigest()
