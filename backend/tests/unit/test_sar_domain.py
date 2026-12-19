"""The SAR validator and deadline rules against the shared vectors (the TypeScript port runs the same file)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from app.domain.sar import EvidenceRef, parse_amounts, parse_citations, sar_deadline, validate_narrative

VECTORS = json.loads((Path(__file__).resolve().parents[3] / "foundry/ontology/test-vectors/sar.json").read_text())
EVIDENCE = [EvidenceRef.from_object(e) for e in VECTORS["evidence"]]


@pytest.mark.parametrize("vector", VECTORS["narratives"], ids=lambda v: v["id"])
def test_narrative_vectors(vector):
    report = validate_narrative(vector["text"], EVIDENCE, VECTORS["subject"])
    errors = sorted({i.code for i in report.issues if i.severity == "ERROR"})
    warnings = sorted({i.code for i in report.issues if i.severity == "WARNING"})
    assert report.valid is vector["valid"]
    assert errors == sorted(set(vector["errors"]))
    assert warnings == sorted(set(vector["warnings"]))


@pytest.mark.parametrize("vector", VECTORS["citations"], ids=lambda v: v["text"])
def test_citation_parsing(vector):
    assert parse_citations(vector["text"]) == vector["labels"]


@pytest.mark.parametrize("vector", VECTORS["deadlines"], ids=lambda v: f"{v['detectedAt']}-{v['today']}")
def test_deadline_vectors(vector):
    d = sar_deadline(
        date.fromisoformat(vector["detectedAt"]),
        date.fromisoformat(vector["today"]),
        suspect_identified=vector["suspectIdentified"],
        filed=vector["filed"],
    ).to_dict()
    assert (d["dueDate"], d["daysRemaining"], d["status"]) == (
        vector["dueDate"],
        vector["daysRemaining"],
        vector["status"],
    )


def test_amounts_inside_citations_are_not_figures():
    assert parse_amounts("wired $26,000 [E6] on 2026-11-28") == [26000.0]
    assert parse_amounts("deposits of USD 9,400.50 and $1.2 million, then $45k") == [9400.5, 1_200_000.0, 45_000.0]


def test_issue_locations_point_at_the_paragraph():
    text = VECTORS["narratives"][0]["text"] + "\n\nThe subject later received $999,999 from an unknown party [E1]."
    report = validate_narrative(text, EVIDENCE, VECTORS["subject"])
    bad = [i for i in report.issues if i.code == "UNGROUNDED_AMOUNT"]
    assert len(bad) == 1 and "999,999" in bad[0].message
    assert bad[0].paragraph == report.paragraphs  # 1-based
