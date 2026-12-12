"""Downloads, with a record of every source used: its address, when it was read and a SHA-256 of what came back.

No keys, tokens or logins are used. A source that can't be reached is recorded as a failure, and the checks that
need it report "did not run" instead of guessing.
"""
from __future__ import annotations

import hashlib
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

AGENT = "CivicAlign-fact-checker/1 (+https://github.com/safire684-ops/civicalign)"


class SourceError(Exception):
    pass


class Fetcher:
    def __init__(self, cache: Path | None = None, timeout: int = 90, retries: int = 3, pause: float = 2.0):
        self.cache, self.timeout, self.retries, self.pause = cache, timeout, retries, pause
        self.used: dict[str, dict] = {}
        self.failed: dict[str, str] = {}

    def _download(self, url: str) -> bytes:
        request = urllib.request.Request(url, headers={"User-Agent": AGENT})
        with urllib.request.urlopen(request, timeout=self.timeout) as r:
            return r.read()

    def get(self, url: str) -> bytes:
        if url in self.failed:
            raise SourceError(self.failed[url])
        path = self.cache / hashlib.sha256(url.encode()).hexdigest() if self.cache else None
        if path and path.exists():
            data = path.read_bytes()
        else:
            last, data = None, None
            for attempt in range(self.retries):
                try:
                    data = self._download(url)
                    break
                except urllib.error.HTTPError as e:
                    last = f"{url} returned HTTP {e.code}"
                    if e.code in (400, 401, 403, 404, 410):
                        break
                except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
                    last = f"{url} could not be reached: {getattr(e, 'reason', e)}"
                time.sleep(self.pause * (attempt + 1))
            if data is None:
                self.failed[url] = last or f"{url} could not be read"
                raise SourceError(self.failed[url])
            if path:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        self.used.setdefault(url, {"url": url, "retrieved_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                   "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)})
        return data

    def text(self, url: str) -> str:
        return self.get(url).decode("utf-8", errors="replace")


class LocalFetcher(Fetcher):
    """Answers from a dict of url -> bytes (tests), recording use the same way."""

    def __init__(self, pages: dict[str, bytes | str]):
        super().__init__(pause=0)
        self.pages = {k: v.encode() if isinstance(v, str) else v for k, v in pages.items()}

    def _download(self, url: str) -> bytes:
        if url not in self.pages:
            raise urllib.error.HTTPError(url, 404, "not found", {}, None)
        return self.pages[url]
