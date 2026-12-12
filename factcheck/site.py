"""The published website, read the way a visitor's browser reads it: the page's embedded data plus its data files.

The checker never reads CivicAlign's code, build folders or verification results. By default it reads the live
site; `--site` can point it at another copy (a folder or address) of the same published files.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .fetch import Fetcher, SourceError

LIVE = "https://safire684-ops.github.io/civicalign/"
PAGE = "civicalign.html"
DATA_FILES = ("votes", "positions", "bills", "nominations", "supplement", "bill_details")
_EMBEDDED = re.compile(r'<script[^>]*\bid="data"[^>]*>(.*?)</script>', re.S)


@dataclass
class Site:
    base: str
    core: dict
    files: dict[str, object]
    missing: dict[str, str] = field(default_factory=dict)

    def link(self, route: str) -> str:
        return f"{self.base}{PAGE}#/{route}"

    @property
    def senators(self) -> dict[str, dict]:
        return {s["id"]: s for s in self.core["senators"]}

    @property
    def votes(self) -> list[dict]:
        sup = self.files.get("supplement") or {}
        return list(self.files.get("votes") or []) + list(sup.get("votes", []))

    @property
    def positions(self) -> dict[str, dict]:
        sup = self.files.get("supplement") or {}
        return {**(self.files.get("positions") or {}), **sup.get("positions", {})}


def _reader(base: str, fetch: Fetcher):
    if re.match(r"https?://", base):
        return lambda name: fetch.text(base + name)
    root = Path(base)
    return lambda name: (root / name).read_text()


def load(base: str = LIVE, fetch: Fetcher | None = None) -> Site:
    base = base if base.endswith("/") else base + "/"
    read = _reader(base, fetch or Fetcher())
    m = _EMBEDDED.search(read(PAGE))
    if not m:
        raise SourceError(f"{base}{PAGE} has no embedded data block")
    core = json.loads(m.group(1).replace("<\\/", "</"))
    files, missing = {}, {}
    for name in DATA_FILES:
        try:
            files[name] = json.loads(read(f"data/{name}.json"))
        except (SourceError, OSError, ValueError) as e:
            missing[name] = str(e)
    link_base = base if re.match(r"https?://", base) else LIVE
    return Site(base=link_base, core=core, files=files, missing=missing)
