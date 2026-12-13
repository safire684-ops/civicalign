"""The evidence the AI review gets for one claim: every official text needed to check each statement in it.

A claim about what a bill changes needs more than the passage it quotes. This gathers, in this order:

  S1  the source the claim cites, in the right version (a fact about the law *without* the bill gets the U.S. Code
      as it stood before this Congress, because today's Code already includes the bill's changes);
  S2  the bill's own section the fact names (for example "Sec. 3"): the amendment text itself;
  S3+ each law that section amends, as it stood before this Congress, around the words the bill strikes;
  each such law as it stands today (the most recent U.S. Code edition), to show later amendments and expirations;
  each U.S. Code section cited next to the quoted words that the bill does NOT change (for example a right a bill's
  exception points to), as it stood before this Congress: the claim may describe it, so its own words are needed;
  the whole bill when it's short, and the opening of any Federal Register rule a resolution names;
  the bill's official status (its actions and any public law it became), to tell "at the time" from "today";
  more passages of a long cited document, where it mentions names and numbers the claim uses;
  and the opening of the cited document (its title, agency and dates) when the excerpt doesn't already start there.
Each source has a role: "bill" (the bill's own text), "before" (a law or rule as it stood before the bill), "cited",
"current", "status", "rule", "opening", "referenced" (a law the bill only refers to) or "definition".

Separately, qualifiers() lists qualifying words next to the quoted words ("Except as provided in this title",
"unless", "subject to", "only if" ...) that the claim doesn't reflect, so the AI has to say what each one does.

Everything is fetched from GovInfo by this program. The AI gets nothing else and may use nothing else. Definitions
of background terms (see definitions()) come from U.S. Code sections or government (.gov) web pages.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from urllib.parse import urlparse

from . import official as O
from .fetch import Fetcher, SourceError
from .text import Text, normal

SECTION_CAP = 12000      # characters of one bill section
HISTORY_AROUND = 3000    # characters either side of the struck words in the old law
OPENING = 1500           # characters of a document's opening
FR_OPENING = 10000       # a Federal Register rule's opening: title, agency, dates, summary and background
RULE_OPENING = 3000      # characters of the opening of a rule a resolution names (title, agency, dates, summary)
WHOLE_BILL = 20000       # a bill this short is shown whole
CURRENT_AROUND = 2000    # characters either side of the changed words in today's law
PASSAGE_AROUND = 1200    # characters either side of a name or number the claim uses, in a long document
STATUS_CAP = 4000        # characters of a bill's official actions
DEFINITION_AROUND = 1500 # characters either side of a term in a definition source
REFERENCED_WHOLE = 6000  # a referenced law this short is shown whole
REFERENCED_AROUND = 2500 # otherwise, this many characters from the subsection the bill points to
REF_BEFORE, REF_AFTER = 300, 400   # where a referenced law's citation may sit, around the quoted words
QUAL_BEFORE, QUAL_AFTER = 700, 250  # where qualifying words may sit, around the quoted words (within one section)
EXISTING_ROLES = ("before", "cited", "rule", "opening", "referenced")   # where a "without the bill" statement's existing law or rule can come from
_FR_CITE = re.compile(r"(\d+)\s+Fed\.\s+Reg\.\s+(\d+)")
_INSERTED = re.compile(r'inserting\s+"([^"]{3,300})"')
_NAMES = re.compile(r"\b(?:[A-Z][A-Za-z.&'-]+(?:\s+(?:of|for|and|the|on|to)\s+|\s+)){1,6}[A-Z][A-Za-z.&'-]+|\$[\d,.]+(?:\s+(?:million|billion|trillion))?|\b\d+(?:\.\d+)?\s*(?:percent|%)")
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


_USC_CITE = re.compile(r"\b(\d+)\s+U\.\s?S\.\s?C\.\s+(?:§+\s*)?" + _SEC_NO + r"((?:\([A-Za-z0-9]+\))*)(?![\w-])(?!\s+note)")   # never a cut-off number ("1541 note" isn't "154")


def referenced_laws(text: str, start: int, end: int, exclude=(), limit: int = 2) -> list[tuple[str, str, str]]:
    """U.S. Code sections cited in or next to the quoted words (text[start:end]) that aren't in `exclude` (the laws
    the bill amends, and the cited source itself): [(title, section, subsection path such as "(b)(2)(B)(ii)")].
    Citations inside the quote come first, then the nearest. "... note" citations (uncodified notes) are left out."""
    lo, hi = max(0, start - REF_BEFORE), min(len(text), end + REF_AFTER)
    found = []
    for m in _USC_CITE.finditer(text, lo, hi):
        inside = start <= m.start() < end
        found.append((not inside, abs(m.start() - start) if m.start() < start else max(0, m.start() - end), (m.group(1), m.group(2)), m.group(3)))
    out, seen = [], set(exclude)
    for _, _, law, path in sorted(found):
        if law not in seen:
            seen.add(law)
            out.append((law[0], law[1], path))
    return out[:limit]


def subsection_excerpt(law: Text, path: str) -> str:
    """The part of a U.S. Code section a citation points to: the whole section when short, else from the deepest
    subsection marker found in order (for "(b)(2)(B)(ii)": "(b)", then "(2)" after it, ...), skipping markers that
    are only cross-references ("subsection (b)")."""
    if len(law.plain) <= REFERENCED_WHOLE:
        return law.plain
    at = 0
    for mark in re.findall(r"\([A-Za-z0-9]+\)", path or ""):
        m = re.compile(r"(?<!section )(?<!paragraph )(?<!clause )" + re.escape(mark) + r"\s").search(law.plain, at)
        if not m:
            break
        at = m.start()
    return law.plain[max(0, at - 500):at + REFERENCED_AROUND]


_QUALIFIER = re.compile(
    r"\b(?:except\s+as\s+(?:otherwise\s+)?provided|except\s+(?:that|for|to\s+the\s+extent|in\s+the\s+case\s+of|as)|unless"
    r"|subject\s+to|only\s+(?:if|to\s+the\s+extent|with\s+respect\s+to|in\s+the\s+case\s+of)|provided(?:,)?\s+(?:that|further)"
    r"|to\s+the\s+extent(?:\s+that)?)\b[^.;:\n]{0,70}", re.I)
_REFLECTS = {"except": ("except", "exception"), "unless": ("unless", "except"), "subject": ("subject to",),
             "only": ("only",), "provided": ("provided", "if ", "as long as"), "to": ("to the extent",)}


def qualifiers(text: Text, start: int, end: int, claim: str, limit: int = 4) -> list[dict]:
    """Qualifying words in the cited text around the quoted words (text.plain[start:end]), within the same bill
    section, that the claim doesn't reflect: [{"label": "Q1", "words": ...}]. A qualifier counts as reflected when
    the claim uses the same kind of word (an "except ..." qualifier and a claim that says "except" or "exception").
    The AI then has to say what each remaining one does; the program can't tell if it matters."""
    plain, said = text.plain, (claim or "").lower()
    heads = [m.start() for m in _SEC.finditer(plain, 0, start)]
    lo = max(start - QUAL_BEFORE, heads[-1] if heads else 0)
    out, seen = [], set()
    for m in _QUALIFIER.finditer(plain, lo, min(len(plain), end + QUAL_AFTER)):
        words = m.group(0)
        if m.end() < len(plain) and plain[m.end()] not in ".;:\n":
            words = re.sub(r"\s+\S*$", "", words)          # cut off mid-word at the length limit: drop the partial word
        words = words.strip(" ,-")
        kind = words.split()[0].lower().rstrip(",")
        if any(k in said for k in _REFLECTS.get(kind, (kind,))) or normal(words).lower() in seen:
            continue
        seen.add(normal(words).lower())
        out.append({"label": f"Q{len(out) + 1}", "words": words})
        if len(out) >= limit:
            break
    return out


def struck_words(section: str) -> list[str]:
    """The words a section strikes from the old law, most specific (longest) first."""
    return sorted({normal(w) for w in _STRUCK.findall(section or "")}, key=len, reverse=True)


def history_excerpt(old: Text, anchors: list[str], near: str | None = None) -> str:
    """The part of the old law the amendment is about: around the first struck words found in it, else (when a bill
    replaces a whole paragraph, so no words are struck) around the passage closest to the words the claim quotes."""
    for words in anchors:
        at, _ = old.find(words)
        if at is not None:
            return old.plain[max(0, at - HISTORY_AROUND):at + len(words) + HISTORY_AROUND]
    at = old.anchor(near) if near else None
    if at is not None:
        return old.plain[max(0, at - HISTORY_AROUND):at + HISTORY_AROUND]
    return old.plain[:2 * HISTORY_AROUND]


_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean(text: str) -> str:
    """Control characters (a stray NUL in some GovInfo pages) can't be passed to Claude Code; they carry no words."""
    return _CONTROL.sub(" ", text)


def inserted_words(section: str) -> list[str]:
    """The words a section inserts into the law, most specific (longest) first."""
    return sorted({normal(w) for w in _INSERTED.findall(section or "")}, key=len, reverse=True)


def status_text(xml: bytes | str, label: str) -> str:
    """A bill's official status from its BILLSTATUS record: any public law it became, and its actions by date."""
    bill = ET.fromstring(xml).find("bill")
    laws = [f"{(i.findtext('type') or '').strip()} {(i.findtext('number') or '').strip()}" for i in bill.findall("laws/item")]
    latest = bill.find("latestAction")
    lines = [f"Official status of {label}.",
             f"Became law: {', '.join(laws)}." if laws else "Became law: no public law is recorded for this bill."]
    if latest is not None:
        lines.append(f"Latest action: {latest.findtext('actionDate')}: {(latest.findtext('text') or '').strip()}")
    seen, actions = set(), []
    for a in bill.findall("actions/item"):
        item = f"{a.findtext('actionDate')}: {(a.findtext('text') or '').strip()}"
        if item not in seen:
            seen.add(item)
            actions.append(item)
    lines.append("Actions, newest first:")
    lines += sorted(actions, reverse=True)
    return "\n".join(lines)[:STATUS_CAP]


_STOP = set("about after against also among being because before below between could does doing during each further having "
            "their there these those through under until where which while would should shall other under".split())


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z-]{4,}", normal(text).lower()) if w not in _STOP}


def best_windows(text: Text, claim: str, shown: str, limit: int = 2, size: int = 2 * PASSAGE_AROUND) -> list[str]:
    """The passages of a long document that share the most of a claim's words, outside the part already shown."""
    want, have = _words(claim), normal(shown)
    if not want:
        return []
    scored = []
    for at in range(0, max(1, len(text.plain) - size // 2), size // 2):
        piece = text.plain[at:at + size]
        score = len(want & _words(piece))
        if score >= 3 and normal(piece[size // 4: size // 4 + 200]) not in have:
            scored.append((score, at, piece))
    out, used = [], []
    for score, at, piece in sorted(scored, key=lambda x: (-x[0], x[1])):
        if all(abs(at - u) >= size for u in used):
            used.append(at)
            out.append(piece)
        if len(out) >= limit:
            break
    return out


def passages(text: Text, claim: str, shown: str, limit: int = 3) -> list[tuple[str, str]]:
    """Where a long document mentions the names and numbers a claim uses, outside the part already shown:
    [(the name or number, the passage)]."""
    out, have = [], normal(shown)
    for m in _NAMES.finditer(claim or ""):
        words = m.group(0).strip()
        if len(words) < 4 or normal(words) in have:
            continue
        at, _ = text.find(words)
        if at is None:
            continue
        piece = text.plain[max(0, at - PASSAGE_AROUND):at + len(words) + PASSAGE_AROUND]
        out.append((words, piece))
        have += " " + normal(piece)
        if len(out) >= limit:
            break
    return out


def definition_url(citation: str) -> str | None:
    """Where a definition may be read: a U.S. Code section ("7 U.S.C. 2012", most recent edition) or a government
    web page (https, a .gov or .mil address). Anything else is refused."""
    citation = (citation or "").strip()
    m = re.fullmatch(r"(\d+)\s+U\.?S\.?C\.?\s+(?:§\s*)?(\d+[A-Za-z0-9-]*)(?:\([A-Za-z0-9]+\))*", citation)
    if m:
        return f"{O.GOVINFO}/link/uscode/{m.group(1)}/{m.group(2)}?year=mostrecent&link-type=html"
    u = urlparse(citation)
    host = (u.hostname or "").lower()
    if u.scheme == "https" and (host.endswith(".gov") or host.endswith(".mil")) and not u.username and not u.port:
        return citation
    return None


def definitions(open_text, term: str, citations: list[str], start: int = 1, limit: int = 2) -> list[dict]:
    """Official definition sources [D1], [D2], ... for one background term: the passage around the term in each
    location the AI named, if that page opens and mentions the term."""
    out = []
    for c in citations[:limit]:
        url = definition_url(c)
        page = open_text(url) if url else None
        if not isinstance(page, Text):
            continue
        at, _ = page.find(term) if term else (None, None)
        at = page.anchor(term, words=2) if at is None and term else at
        if at is None and len(page.plain) <= 3 * DEFINITION_AROUND:
            at = 0
        if at is None:
            continue
        out.append({"label": f"D{start + len(out)}", "title": f"Definition source for \"{term}\": {c}", "url": url, "role": "definition",
                    "text": clean(page.plain[max(0, at - DEFINITION_AROUND):at + len(term) + DEFINITION_AROUND])})
    return out


def gather(fetch: Fetcher, open_text, claim: dict, congress: int, cited_url: str, cited: Text, cited_excerpt: str,
           cited_at: int | None) -> list[dict]:
    """The labelled sources for one claim: [{"label", "title", "url", "role", "text"}], text being what the AI is shown."""
    s1_role = "bill" if claim["source"] == "bill" else ("before" if cited_url and "year=" in cited_url else "cited")
    sources = [{"label": "S1", "title": f"The source the claim cites: {claim['source']}", "url": cited_url, "role": s1_role,
                "text": cited_excerpt}]
    add = lambda title, url, role, text: sources.append({"label": f"S{len(sources) + 1}", "title": title, "url": url, "role": role, "text": text})
    bill_url = O.text_url("bill", congress, claim["type"], claim["number"], claim["version"])
    bill = cited if claim["source"] == "bill" else open_text(bill_url)
    section = bill_section(bill, claim.get("part")) if isinstance(bill, Text) else None
    if section:
        if claim["source"] == "bill" and claim.get("quote") and Text(section).find(claim["quote"])[0] is not None:
            sources[0]["text"] = section            # the cited passage is inside the section: show the whole section once
        elif section not in cited_excerpt:
            add(f"{claim['label']}, {claim['part']} (the bill's own text)", bill_url, "bill", section)
    if isinstance(bill, Text) and len(bill.plain) <= WHOLE_BILL and claim["source"] != "bill" and not section:
        add(f"{claim['label']}: the whole bill (its own text)", bill_url, "bill", bill.plain)
    if isinstance(bill, Text) and len(bill.plain) <= WHOLE_BILL:
        for vol, page in sorted(set(_FR_CITE.findall(bill.plain)))[:2]:
            rule_url = O.text_url(f"{vol} FR {page}", congress, claim["type"], claim["number"], claim["version"])
            if rule_url == cited_url:
                continue
            rule = open_text(rule_url)
            if isinstance(rule, Text):
                add(f"The rule the bill names, {vol} FR {page}, as published (opening: title, agency, dates, summary)", rule_url, "rule",
                    rule.plain[:RULE_OPENING])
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
            add(f"{title} U.S.C. {sec} as it stood before this Congress ({before[1]} edition): the law the bill changes", before[0],
                "before", history_excerpt(old, struck_words(amendment) or struck_words(section), claim.get("quote")))
        today_url = f"{O.GOVINFO}/link/uscode/{title}/{sec}?year=mostrecent&link-type=html"
        today = open_text(today_url)
        if isinstance(today, Text):
            edition = re.search(r"United States Code, (\d{4}) Edition", today.plain[:600])
            excerpt_now = history_excerpt(today, inserted_words(amendment) + struck_words(amendment), claim.get("quote"))
            if isinstance(old, Text) and excerpt_now == history_excerpt(old, inserted_words(amendment) + struck_words(amendment), claim.get("quote")):
                pass                                 # no change since: the old text already shows it
            else:
                add(f"{title} U.S.C. {sec} as it stands today ({edition.group(1) + ' edition, ' if edition else ''}the most recent on GovInfo)",
                    today_url, "current", excerpt_now[:2 * CURRENT_AROUND + 600])
    amended = {(t, sec) for t, sec, _ in amended_laws(section or "", irc_default=irc, near=near)}
    own = re.search(r"/link/uscode/(\d+)/([^?]+)", cited_url or "")
    if own:
        amended.add((own.group(1), own.group(2)))
    if cited_at is not None and claim.get("quote"):
        for title, sec, path in referenced_laws(cited.plain, cited_at, cited_at + len(normal(claim["quote"])), exclude=amended):
            before = O.edition_before(f"{O.GOVINFO}/link/uscode/{title}/{sec}?link-type=html", congress)
            law = open_text(before[0])
            if isinstance(law, Text) and law.plain.strip():
                add(f"{title} U.S.C. {sec} as it stood before this Congress ({before[1]} edition): a law the claim's text refers to "
                    f"without changing it{', at ' + path if path else ''}", before[0], "referenced", subsection_excerpt(law, path))
    if len(cited.plain) > len(cited_excerpt) + 200:
        shown = cited_excerpt
        for words, piece in passages(cited, claim.get("claim") or "", shown):
            add(f"More of {claim['source']}: where it mentions \"{words}\"", cited_url, sources[0]["role"], piece)
            shown += " " + piece
        for piece in best_windows(cited, claim.get("claim") or "", shown):
            add(f"More of {claim['source']}: a passage sharing many of the claim's words", cited_url, sources[0]["role"], piece)
    try:
        add(f"The official status of {claim['label']} (Library of Congress bill status, via GovInfo)",
            O.billstatus_url(congress, claim["type"], claim["number"]), "status",
            status_text(fetch.get(O.billstatus_url(congress, claim["type"], claim["number"])), claim["label"]))
    except (SourceError, ET.ParseError, AttributeError):
        pass
    if re.search(r"\bFR\b|Public Law", claim["source"]) and not sources[0]["text"].startswith(cited.plain[:200]):
        size = FR_OPENING if re.search(r"\bFR\b", claim["source"]) else OPENING
        what = "title, agency, dates, summary and background" if size == FR_OPENING else "title, agency, dates"
        add(f"The opening of {claim['source']} ({what})", cited_url, "opening", cited.plain[:size])
    for src in sources:
        src["text"] = clean(src["text"])
    return sources
