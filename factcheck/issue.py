"""Keep one GitHub issue, "50degrees fact-check report", showing the latest report.

It stays open while anything needs review or any check didn't run, and closes itself when a run is fully clean.
It reports only: it never touches the website. Needs GH_TOKEN and GITHUB_REPOSITORY; RUN_URL links the run.
"""
from __future__ import annotations

import json
import os
import urllib.request

from .report import markdown

TITLE = "50degrees fact-check report"
OLD_TITLES = ("CivicAlign fact-check report",)      # the site's earlier name: an open issue under it is found and retitled
MAX_BODY = 60000


def api(path: str, method: str = "GET", payload: dict | None = None):
    request = urllib.request.Request(f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/{path}", method=method,
                                     data=json.dumps(payload).encode() if payload is not None else None,
                                     headers={"Authorization": f"Bearer {os.environ['GH_TOKEN']}", "Accept": "application/vnd.github+json",
                                              "User-Agent": "CivicAlign fact checker"})
    with urllib.request.urlopen(request, timeout=60) as r:
        return json.loads(r.read() or "null")


def needs_attention(rep: dict) -> bool:
    return bool(rep["findings"]) or any(not c["ran"] for c in rep["coverage"])


def body(rep: dict, run_url: str) -> str:
    for limit in (40, 25, 15, 8, 3, 0):
        text = markdown(rep, limit=limit, run_url=run_url)
        if len(text) <= MAX_BODY:
            return text
    return text[:MAX_BODY]


def apply(rep: dict, run_url: str = "", call=api) -> str:
    """"opened", "updated", "closed" or "nothing"."""
    existing = [i for i in call("issues?state=open&per_page=100") if i["title"] in (TITLE, *OLD_TITLES) and "pull_request" not in i]
    if needs_attention(rep):
        if existing:
            call(f"issues/{existing[0]['number']}", "PATCH", {"body": body(rep, run_url), **({"title": TITLE} if existing[0]["title"] != TITLE else {})})
            return "updated"
        call("issues", "POST", {"title": TITLE, "body": body(rep, run_url)})
        return "opened"
    for i in existing:
        call(f"issues/{i['number']}", "PATCH", {"body": body(rep, run_url), "state": "closed"})
    return "closed" if existing else "nothing"
