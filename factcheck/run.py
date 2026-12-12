"""Run every deterministic check against the published site, plus the AI stage's recorded results, into one report."""
from __future__ import annotations

from pathlib import Path

from . import ai, report
from .checks import DETERMINISTIC
from .fetch import Fetcher, SourceError
from .model import CheckResult, not_run
from .site import LIVE, load

NEEDS = {"floor_votes": ("votes", "supplement", "positions"), "individual_votes": ("positions", "supplement"),
         "bill_status": ("bills", "bill_details"), "bill_fact_quotes": ("bills",)}


def run(site_base: str = LIVE, fetch: Fetcher | None = None, ledger: Path = ai.LEDGER) -> tuple[dict, list[str]]:
    """(report, crashes). A check whose source can't be reached is listed as not run, with the reason. A check that
    fails for any other reason is listed the same way and also returned in `crashes`, so the job can fail loudly."""
    fetch = fetch or Fetcher()
    site = load(site_base, fetch)
    results: list[CheckResult] = []
    crashes = []
    for check in DETERMINISTIC:
        title = (check.__doc__ or check.__name__).strip().splitlines()[0]
        lacking = [n for n in NEEDS.get(check.__name__, ()) if n in site.missing]
        if lacking:
            results.append(not_run(check.__name__, title, "deterministic", f"the site's {', '.join(lacking)} file couldn't be read"))
            continue
        try:
            results.append(check(site, fetch))
        except SourceError as e:
            results.append(not_run(check.__name__, title, "deterministic", f"a source couldn't be reached: {e}"))
        except Exception as e:  # noqa: BLE001 - a broken check is reported as not run and fails the job
            results.append(not_run(check.__name__, title, "deterministic", f"the check itself failed: {type(e).__name__}: {e}"))
            crashes.append(f"{check.__name__}: {type(e).__name__}: {e}")
    results += ai.recorded(site, ledger)
    return report.build(results, site.base, fetch.used, fetch.failed, site.missing, ai.summary(site, ledger)), crashes
