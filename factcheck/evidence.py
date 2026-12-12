"""The evidence the AI review gets for one claim: every official text needed to check each statement in it.

A claim about what a bill changes needs more than the passage it quotes. This gathers, in this order:

  S1  the source the claim cites, in the right version (a fact about the law *without* the bill gets the U.S. Code
      as it stood before this Congress, because today's Code already includes the bill's changes);
  S2  the bill's own section the fact names (for example "Sec. 3"): the amendment text itself;
  S3+ each law that section amends, as it stood before this Congress, around the words the bill strikes;
  and the opening of the cited document (its title, agency and dates) when the excerpt doesn't already start there.

Everything is fetched from GovInfo by this program. The AI gets nothing else and may use nothing else.
"""
from __future__ import annotations

import re

from . import official as O
from .fetch import Fetcher, SourceError
from .text import Text, normal

SECTION_CAP = 12000      # characters of one bill section
HISTORY_AROUND = 3000    # characters either side of the struck words in the old law
OPENING = 1500           # characters of a document's opening
_SEC = re.compile(r"\b(?:SEC|Sec)\.\s+(\d+[A-Za-z]?)\.")
_SEC_NO = r"(\d+[A-Za-z]*(?:-\d+[a-z]*)?)"
_SUB = r"(?:\([A-Za-z0-9]+\))*"
_AMENDED = r"(?:,\s+as\s+amended\s+by\s+[^,]{1,120},)?\s+is\s+(?:further\s+)?amended"   # ", as amended by this Act,"
# "(8 U.S.C. 1226(e)) is amended"
_USC_AMENDED = re.compile(r"\((\d+)\s+U\.S\.C\.\s+" + _SEC_NO + _SUB + r"\)" + _AMENDED)
# "section 36B(b)(3)(A) of the Internal Revenue Code of 1986 is amended"
_IRC_AMENDED = re.compile(r"[Ss]ection\s+" + _SEC_NO + _SUB + r"\s+of\s+the\s+Internal\s+Revenue\s+Code\s+of\s+1986" + _AMENDED)
# "Section 24(h) is amended", in a bill that says its amendments are to the Internal Revenue Code unless stated
_BARE_AMENDED = re.compile(r"(?:^|[.\s-])[Ss]ection\s+" + _SEC_NO + _SUB + _AMENDED)
IRC_DEFAULT = "shall be considered to be made to a section or other provision of the Internal Revenue Code of 1986"
_STRUCK = re.compile(r'striking\s+"([^"]{3,300})"')


def bill_section(text: Text, part: str | None) -> str | None:
    """The text of one section of a bill, e.g. part "Sec. 3". A bill's table of contents names its sections too, so
    of all the places the heading appears, the one followed by the most text before the next section is used."""
    m = re.search(r"(\d+[A-Za-z]?)", part or "")
    if not m or not (part or "").lower().startswith("sec"):
        return None
    heads = [(h.start(), h.group(1)) for h in _SEC.finditer(text.plain)]
    best = None
    for i, (at, num) in enumerate(heads):
        if num.upper() == m.group(1).upper():
            end = heads[i + 1][0] if i + 1 < len(heads) else len(text.plain)
            if best is None or end - at > best[1] - best[0]:
                best = (at, end)
    return text.plain[best[0]:min(best[1], best[0] + SECTION_CAP)] if best else None


def amended_laws(section: str, irc_default: bool = False, limit: int = 3, near: int | None = None) -> list[tuple[str, str, str]]:
    """The U.S. Code sections a bill section says it amends, e.g. "(8 U.S.C. 1226(e)) is amended" -> ("8", "1226",
    the amendment's own text). Laws a section only mentions are left out. Internal Revenue Code sections are Title 26.
    With `near` (where the claim's quote is in the section), the amendment that governs the quoted words comes
    first: the nearest one before it, then the others by distance."""
    section = section or ""
    found = [(m.start(), ("26", m.group(1))) for m in _IRC_AMENDED.finditer(section)]
    found += [(m.start(), (m.group(1), m.group(2))) for m in _USC_AMENDED.finditer(section)]
    if irc_default:
        found += [(m.start(), ("26", m.group(1))) for m in _BARE_AMENDED.finditer(section)]
    starts = sorted({at for at, _ in found})
    segment = {at: section[at:next((s for s in starts if s > at), len(section))] for at in starts}
    order = sorted(found, key=lambda x: (x[0] > near, abs(near - x[0]))) if near is not None else sorted(found)
    out, seen = [], set()
    for at, law in order:
        if law not in seen:
            seen.add(law)
            out.append((law[0], law[1], segment[at]))
    return out[:limit]


def struck_words(section: str) -> list[str]:
    """The words a section strikes from the old law, most specific (longest) first."""
    return sorted({normal(w) for w in _STRUCK.findall(section or "")}, key=len, reverse=True)


def history_excerpt(old: Text, anchors: list[str]) -> str:
    """The part of the old law the amendment is about: around the first struck words found in it."""
    for words in anchors:
        at, _ = old.find(words)
        if at is not None:
            return old.plain[max(0, at - HISTORY_AROUND):at + len(words) + HISTORY_AROUND]
    return old.plain[:2 * HISTORY_AROUND]


_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean(text: str) -> str:
    """Control characters (a stray NUL in some GovInfo pages) can't be passed to Claude Code; they carry no words."""
    return _CONTROL.sub(" ", text)


def gather(fetch: Fetcher, open_text, claim: dict, congress: int, cited_url: str, cited: Text, cited_excerpt: str,
           cited_at: int | None) -> list[dict]:
    """The labelled sources for one claim: [{"label", "title", "url", "text"}], text being what the AI is shown."""
    sources = [{"label": "S1", "title": f"The source the claim cites: {claim['source']}", "url": cited_url, "text": cited_excerpt}]
    bill_url = O.text_url("bill", congress, claim["type"], claim["number"], claim["version"])
    bill = cited if claim["source"] == "bill" else open_text(bill_url)
    section = bill_section(bill, claim.get("part")) if isinstance(bill, Text) else None
    if section:
        if claim["source"] == "bill" and claim.get("quote") and Text(section).find(claim["quote"])[0] is not None:
            sources[0]["text"] = section            # the cited passage is inside the section: show the whole section once
        elif section not in cited_excerpt:
            sources.append({"label": f"S{len(sources) + 1}", "title": f"{claim['label']}, {claim['part']} (the bill's own text)",
                            "url": bill_url, "text": section})
    irc = isinstance(bill, Text) and IRC_DEFAULT in bill.plain
    near = None
    if section and claim.get("quote"):
        sec_text = Text(section)
        near = sec_text.find(claim["quote"])[0]
        near = sec_text.anchor(claim["quote"]) if near is None else near
    for title, sec, amendment in amended_laws(section or "", irc_default=irc, near=near):
        now = f"{O.GOVINFO}/link/uscode/{title}/{sec}?link-type=html"
        before = O.edition_before(now, congress)
        if before[0] == cited_url:
            continue                                  # S1 is already that law as it stood before this Congress
        old = open_text(before[0])
        if isinstance(old, Text):
            sources.append({"label": f"S{len(sources) + 1}",
                            "title": f"{title} U.S.C. {sec} as it stood before this Congress ({before[1]} edition): the law the bill changes",
                            "url": before[0], "text": history_excerpt(old, struck_words(amendment) or struck_words(section))})
    if re.search(r"\bFR\b|Public Law", claim["source"]) and not sources[0]["text"].startswith(cited.plain[:200]):
        sources.append({"label": f"S{len(sources) + 1}", "title": f"The opening of {claim['source']} (title, agency, dates)",
                        "url": cited_url, "text": cited.plain[:OPENING]})
    for src in sources:
        src["text"] = clean(src["text"])
    return sources
