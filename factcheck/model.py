"""What a check produces: findings, and a record of what the check covered (or why it didn't run)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

# The five classifications the owner chose. "Verified" items are counted per check; only the other four become
# individual findings, each with the claim, where it appears, the source links, the evidence and the reason.
VERIFIED = "Verified"
INCORRECT = "Potentially Incorrect"
OUTDATED = "Outdated"
INCONSISTENT = "Inconsistent"
UNVERIFIABLE = "Unable to Verify"
# For AI-written claims (owner's decision, 2026-12-12), omissions are kept apart from factual contradictions:
MATERIAL_OMISSION = "Material Omission"   # leaves out a condition that significantly changes the claim's meaning
MINOR_OMISSION = "Minor Omission"         # leaves out a narrow exception that doesn't substantially change it
# Every legislative statement is verified, but a plain-language background explanation has no official definition yet:
BACKGROUND_PENDING = "Background Not Yet Verified"
# Every statement is supported, but a "without this bill" conclusion rests on laws, rules and bill status only:
# court decisions were not checked (owner's decision, 2026-12-12).
LEGISLATIVE_ONLY = "Supported by Legislative and Regulatory Sources"
# Two independent AI reviews of the same claim reached different results; both are kept (owner's decision, 2026-12-12).
DISAGREEMENT = "AI Review Disagreement — Human Review Required"
STATUSES = (VERIFIED, INCORRECT, MATERIAL_OMISSION, OUTDATED, INCONSISTENT, UNVERIFIABLE, MINOR_OMISSION,
            BACKGROUND_PENDING, LEGISLATIVE_ONLY, DISAGREEMENT)

# Serious factual errors are reviewed first: a wrong vote, count, score, party, state, seat or bill fact.
SERIOUS, MODERATE, MINOR = "serious", "moderate", "minor"
SEVERITIES = (SERIOUS, MODERATE, MINOR)


@dataclass
class Finding:
    check: str               # the check's id
    status: str              # one of STATUSES other than Verified
    severity: str            # one of SEVERITIES
    claim: str               # what the published site says, in words
    where: str               # link to the place on the site
    sources: list[str]       # official source links
    evidence: str            # what the source says (supporting or conflicting)
    reason: str              # why it was flagged
    site_value: str | None = None
    source_value: str | None = None

    def __post_init__(self):
        if self.status not in STATUSES or self.status == VERIFIED:
            raise ValueError(f"a finding's status must be one of {STATUSES[1:]}, not {self.status!r}")
        if self.severity not in SEVERITIES:
            raise ValueError(f"unknown severity {self.severity!r}")
        if not self.sources:
            raise ValueError("every finding needs at least one source link")


@dataclass
class CheckResult:
    id: str
    title: str
    stage: str                       # "deterministic" or "ai"
    ran: bool = True
    not_run_reason: str | None = None
    checked: int = 0                 # individual claims or figures compared
    verified: int = 0                # of those, how many matched the official source
    findings: list[Finding] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def flag(self, **kw) -> None:
        self.checked += 1
        self.findings.append(Finding(check=self.id, **kw))

    def ok(self, n: int = 1) -> None:
        self.checked += n
        self.verified += n

    def as_dict(self) -> dict:
        return asdict(self)


def not_run(id: str, title: str, stage: str, reason: str) -> CheckResult:
    return CheckResult(id=id, title=title, stage=stage, ran=False, not_run_reason=reason)
