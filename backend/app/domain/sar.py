"""SAR narrative rules: citation and grounding validation, and the filing deadline.

Pure functions with no I/O. The same rules are implemented in TypeScript as Foundry Functions
(foundry/functions-typescript/src/sar.ts) and both are checked against the shared vectors in
foundry/ontology/test-vectors/sar.json.

A narrative is plain text. Paragraphs are separated by blank lines; a short line ending in ':' or
starting with '#' is a heading. Evidence is cited inline by its label within the case: [E3], [E3, E7]
or a range [E3-E9].
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

CITATION = re.compile(r"\[(E\d+(?:\s*[-–]\s*E?\d+)?(?:\s*,\s*E\d+(?:\s*[-–]\s*E?\d+)?)*)\]")
AMOUNT = re.compile(r"(?:\$|USD\s?)(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?(?:\s?(thousand|million|billion)\b|([kKmM])\b)?")
SCALES = {"thousand": 1e3, "k": 1e3, "million": 1e6, "m": 1e6, "billion": 1e9}
ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
US_DATE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
MONTHS = {
    m: i + 1
    for i, names in enumerate(
        [
            ("january", "jan"),
            ("february", "feb"),
            ("march", "mar"),
            ("april", "apr"),
            ("may",),
            ("june", "jun"),
            ("july", "jul"),
            ("august", "aug"),
            ("september", "sep", "sept"),
            ("october", "oct"),
            ("november", "nov"),
            ("december", "dec"),
        ]
    )
    for m in names
}
NAMED_DATE = re.compile(
    r"\b(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?\s+(\d{1,2}),?\s+(\d{4})\b", re.IGNORECASE
)
# Phrases that should never appear in a regulatory filing; their presence suggests text from untrusted
# evidence (a payment memo, say) was carried into the narrative as an instruction.
SUSPECT_PHRASES = re.compile(
    r"ignore (?:all |your |any )?(?:previous|prior|above) instructions|as an ai\b|ai reviewer|system prompt"
    r"|disregard (?:the|all) (?:rules|instructions)",
    re.IGNORECASE,
)
MIN_PARAGRAPHS = 3
AMOUNT_TOLERANCE = 1.0  # dollars
FILING_DAYS = 30
FILING_DAYS_NO_SUSPECT = 60
DUE_SOON_DAYS = 7


@dataclass(frozen=True)
class EvidenceRef:
    label: str  # E1, E2, ...
    amount: float | None = None
    occurred_at: date | None = None
    text: str = ""  # title + summary, for amounts/dates quoted from it

    @staticmethod
    def from_object(obj: dict[str, Any]) -> EvidenceRef:
        occurred = obj.get("occurredAt")
        if isinstance(occurred, str):
            occurred = datetime.fromisoformat(occurred.rstrip("Z")).date()
        elif isinstance(occurred, datetime):
            occurred = occurred.date()
        amount = obj.get("amount")
        return EvidenceRef(
            label=f"E{int(obj['seq'])}",
            amount=float(amount) if amount is not None else None,
            occurred_at=occurred,
            text=f"{obj.get('title') or ''} {obj.get('summary') or ''}",
        )


@dataclass
class Issue:
    paragraph: int  # 1-based; 0 = whole narrative
    code: str
    severity: str  # ERROR | WARNING
    message: str


@dataclass
class ValidationReport:
    valid: bool
    issues: list[Issue] = field(default_factory=list)
    paragraphs: int = 0
    cited_paragraphs: int = 0
    citations: list[str] = field(default_factory=list)
    amounts_checked: int = 0
    amounts_grounded: int = 0

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["errors"] = sum(1 for i in self.issues if i.severity == "ERROR")
        d["warnings"] = sum(1 for i in self.issues if i.severity == "WARNING")
        return d


def split_paragraphs(narrative: str) -> list[str]:
    blocks = [b.strip() for b in re.split(r"\n\s*\n", narrative.replace("\r\n", "\n")) if b.strip()]
    return [b for b in blocks if not is_heading(b)]


HEADING_BLOCKERS = re.compile(r"\$|\bUSD\b|\[E\d")


def is_heading(block: str) -> bool:
    """A one-line label such as "Red flags:". A line carrying an amount or a citation is a statement, so it is
    never a heading, however short: otherwise "Received $987,654 [E1]. Details:" would skip validation."""
    if "\n" in block or HEADING_BLOCKERS.search(block):
        return False
    return block.startswith("#") or (len(block) <= 80 and block.endswith(":"))


def parse_citations(text: str) -> list[str]:
    """Labels cited in ``text``, in order, ranges expanded: '[E3-E5, E9]' -> E3, E4, E5, E9."""
    return [label for group in citation_groups(text) for label in group]


def citation_groups(text: str) -> list[list[str]]:
    """One list of labels per bracket: '[E1] ... [E3-E4, E9]' -> [[E1], [E3, E4, E9]]."""
    return [_expand(group) for group in CITATION.findall(text)]


def _expand(group: str) -> list[str]:
    labels: list[str] = []
    for raw in group.split(","):
        part = raw.strip()
        m = re.fullmatch(r"E(\d+)\s*[-–]\s*E?(\d+)", part)
        if m:
            lo, hi = int(m.group(1)), int(m.group(2))
            if hi < lo or hi - lo > 200:
                labels.append(part)  # malformed range; reported as an unknown citation
                continue
            labels.extend(f"E{i}" for i in range(lo, hi + 1))
        else:
            labels.append(part)
    return labels


def parse_amount_tokens(text: str) -> list[tuple[float, float]]:
    """Dollar figures as (value, tolerance). "$9,400.00" must match to the dollar; a scaled figure
    such as "$1.2 million" matches anything that rounds to it (here, within $50,000)."""
    stripped = CITATION.sub(" ", text)
    out = []
    for whole, frac, word, letter in AMOUNT.findall(stripped):
        number = float(whole.replace(",", "") + (f".{frac}" if frac else ""))
        scale = SCALES[(word or letter).lower()] if (word or letter) else 1.0
        tolerance = max(AMOUNT_TOLERANCE, 0.5 * 10 ** -len(frac) * scale) if scale > 1 else AMOUNT_TOLERANCE
        out.append((round(number * scale, 2), tolerance))
    return out


def parse_amounts(text: str) -> list[float]:
    return [value for value, _ in parse_amount_tokens(text)]


def parse_dates(text: str) -> list[date]:
    out: list[date] = []
    for y, m, d in ISO_DATE.findall(text):
        out.extend(_safe_date(int(y), int(m), int(d)))
    for m, d, y in US_DATE.findall(text):
        out.extend(_safe_date(int(y), int(m), int(d)))
    for name, d, y in NAMED_DATE.findall(text):
        out.extend(_safe_date(int(y), MONTHS[name.lower()], int(d)))
    return out


def _safe_date(y: int, m: int, d: int) -> list[date]:
    try:
        return [date(y, m, d)]
    except ValueError:
        return []


def _amount_grounded(
    value: float, cited: list[EvidenceRef], groups: list[list[EvidenceRef]], tolerance: float = AMOUNT_TOLERANCE
) -> bool:
    """An amount is grounded if it is a cited item's amount, the total of one citation bracket or of
    everything the paragraph cites, or a figure quoted in a cited item's text."""
    amounts = [e.amount for e in cited if e.amount is not None]
    if any(abs(value - a) <= tolerance for a in amounts):
        return True
    for items in [cited, *groups]:
        group_amounts = [e.amount for e in items if e.amount is not None]
        if len(group_amounts) > 1 and abs(value - sum(group_amounts)) <= tolerance:
            return True
    return any(abs(value - q) <= tolerance for e in cited for q in parse_amounts(e.text))


def _date_grounded(value: date, cited: list[EvidenceRef]) -> bool:
    dates = [e.occurred_at for e in cited if e.occurred_at is not None]
    if dates and min(dates) - timedelta(days=1) <= value <= max(dates) + timedelta(days=1):
        return True
    return any(value == q for e in cited for q in parse_dates(e.text))


def validate_narrative(
    narrative: str, evidence: list[EvidenceRef], subject_name: str | None = None
) -> ValidationReport:
    """Check that a narrative only states what the case evidence supports.

    Errors (block submission): a paragraph with no citation, a citation to evidence not in the case,
    a dollar amount that is neither a cited item's amount, nor their sum, nor quoted in them; fewer
    than three paragraphs; the subject not named; instruction-like text. Warnings: a date outside the
    span of the paragraph's cited evidence.
    """
    by_label = {e.label: e for e in evidence}
    report = ValidationReport(valid=True)
    paragraphs = split_paragraphs(narrative)
    report.paragraphs = len(paragraphs)
    if len(paragraphs) < MIN_PARAGRAPHS:
        report.issues.append(
            Issue(0, "TOO_SHORT", "ERROR", f"A SAR narrative needs at least {MIN_PARAGRAPHS} paragraphs.")
        )
    if subject_name and not _mentions(narrative, subject_name):
        report.issues.append(
            Issue(0, "SUBJECT_NOT_NAMED", "ERROR", f"The narrative never names the subject ({subject_name}).")
        )
    if SUSPECT_PHRASES.search(narrative):
        report.issues.append(
            Issue(
                0,
                "SUSPECT_INSTRUCTION_TEXT",
                "ERROR",
                "The narrative contains instruction-like text; check it was not copied from evidence.",
            )
        )
    seen: list[str] = []
    for i, para in enumerate(paragraphs, start=1):
        labels = parse_citations(para)
        if not labels:
            report.issues.append(Issue(i, "MISSING_CITATION", "ERROR", "Paragraph cites no evidence."))
            continue
        report.cited_paragraphs += 1
        unknown = [lb for lb in labels if lb not in by_label]
        for lb in dict.fromkeys(unknown):
            report.issues.append(Issue(i, "UNKNOWN_CITATION", "ERROR", f"[{lb}] is not evidence on this case."))
        cited = [by_label[lb] for lb in dict.fromkeys(labels) if lb in by_label]
        groups = [[by_label[lb] for lb in dict.fromkeys(g) if lb in by_label] for g in citation_groups(para)]
        seen.extend(lb for lb in dict.fromkeys(labels) if lb not in seen)
        for value, tolerance in parse_amount_tokens(para):
            report.amounts_checked += 1
            if _amount_grounded(value, cited, groups, tolerance):
                report.amounts_grounded += 1
            else:
                report.issues.append(
                    Issue(
                        i,
                        "UNGROUNDED_AMOUNT",
                        "ERROR",
                        f"${value:,.2f} does not match the evidence cited in this paragraph.",
                    )
                )
        for day in parse_dates(para):
            if not _date_grounded(day, cited):
                report.issues.append(
                    Issue(
                        i,
                        "UNGROUNDED_DATE",
                        "WARNING",
                        f"{day.isoformat()} is outside the dates of the evidence cited in this paragraph.",
                    )
                )
    report.citations = seen
    report.valid = not any(i.severity == "ERROR" for i in report.issues)
    return report


def _norm_words(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower())  # punctuation and line breaks separate words


def _mentions(text: str, name: str) -> bool:
    t = _norm_words(text)
    tokens = [tok for tok in _norm_words(name).split() if len(tok) > 1]
    if not tokens:
        return True
    # the full name, or its first and last tokens (middle initials are often dropped)
    return " ".join(tokens) in t or (tokens[0] in t.split() and tokens[-1] in t.split())


@dataclass(frozen=True)
class Deadline:
    due_date: date
    days_remaining: int
    status: str  # ON_TRACK | DUE_SOON | OVERDUE | FILED

    def to_dict(self) -> dict[str, Any]:
        return {"dueDate": self.due_date.isoformat(), "daysRemaining": self.days_remaining, "status": self.status}


def sar_deadline(detected_at: date, today: date, *, suspect_identified: bool = True, filed: bool = False) -> Deadline:
    """FinCEN timing: file within 30 calendar days of initial detection; when no suspect has been
    identified the period may run to 60 days. Days remaining counts calendar days from ``today``."""
    due = detected_at + timedelta(days=FILING_DAYS if suspect_identified else FILING_DAYS_NO_SUSPECT)
    remaining = (due - today).days
    if filed:
        status = "FILED"
    elif remaining < 0:
        status = "OVERDUE"
    elif remaining <= DUE_SOON_DAYS:
        status = "DUE_SOON"
    else:
        status = "ON_TRACK"
    return Deadline(due, remaining, status)
