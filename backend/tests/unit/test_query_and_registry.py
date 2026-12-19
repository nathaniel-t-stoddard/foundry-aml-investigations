from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from sqlalchemy.dialects import postgresql

from app.ontology.query import compile_where, match_in_memory
from app.ontology.registry import OntologyError, _parse, load_ontology

ONTOLOGY = Path(__file__).resolve().parents[3] / "foundry/ontology/ontology.yaml"


@pytest.fixture(scope="module")
def onto():
    return load_ontology(ONTOLOGY)


def test_ontology_loads_with_bidirectional_links(onto):
    assert {"Entity", "SourceRecord", "Account", "Transaction", "Alert", "Case", "Evidence", "ScreeningHit"} <= set(
        onto.object_types
    )
    to_entity = onto.link("Alert", "entity")
    assert (to_entity.target, to_entity.cardinality, to_entity.source_property) == ("Entity", "ONE", "entityId")
    back = onto.link("Entity", "alerts")
    assert (back.target, back.cardinality, back.target_property) == ("Alert", "MANY", "entityId")
    assert onto.action_type("saveSarDraft").parameters["narrative"].min_length == 200
    assert "Alert (pk alertId)" in onto.describe_for_llm()
    assert onto.object_type("Transaction").indexed_properties == (
        "entityId",
        "accountId",
        "counterpartyId",
        "counterpartyEntityId",
    )


def test_indexed_properties_must_exist():
    raw = yaml.safe_load(ONTOLOGY.read_text())
    raw["objectTypes"][0]["indexedProperties"] = ["nope"]
    with pytest.raises(OntologyError, match="indexed property nope"):
        _parse(raw)


def test_ontology_rejects_bad_definitions():
    raw = yaml.safe_load(ONTOLOGY.read_text())
    raw["linkTypes"].append(
        {
            "apiName": "bad",
            "from": "Alert",
            "to": "Entity",
            "foreignKey": "nope",
            "fromLinkName": "x",
            "toLinkName": "y",
        }
    )
    with pytest.raises(OntologyError, match="no property nope"):
        _parse(raw)
    raw = yaml.safe_load(ONTOLOGY.read_text())
    raw["objectTypes"][0]["primaryKey"] = "missing"
    with pytest.raises(OntologyError, match="primary key"):
        _parse(raw)


def _sql(onto, where):
    clause = compile_where(onto.object_type("Alert"), where)
    return str(clause.compile(dialect=postgresql.dialect()))


def test_compile_uses_bound_parameters(onto):
    sql = _sql(
        onto, {"entityId": {"$in": ["ENT-C1", "x'); DROP TABLE ontology_objects;--"]}, "modelScore": {"$lt": 0.5}}
    )
    assert "DROP TABLE" not in sql
    assert "%(" in sql  # values are parameters, never inlined


def test_string_filters_compile_to_the_indexed_expression(onto):
    # the seed's expression indexes are on (properties->>'x'); wrapping it in CAST() would stop the
    # planner using them (verified with EXPLAIN: Index Scan using ix_prop_entityid)
    sql = _sql(onto, {"entityId": "ENT-C1"})
    assert sql.startswith("(ontology_objects.properties ->> %(properties_1)s::TEXT) = ")
    assert "CAST" not in sql


def test_unknown_property_and_operator_rejected(onto):
    with pytest.raises(OntologyError, match="no property"):
        _sql(onto, {"entityId; DROP TABLE x": "ENT-C1"})
    with pytest.raises(OntologyError, match="Unsupported operator"):
        _sql(onto, {"entityId": {"$regex": ".*"}})
    with pytest.raises(OntologyError, match="not valid"):
        _sql(onto, {"modelScore": {"$lt": "fifty"}})
    with pytest.raises(OntologyError, match="too deep"):
        nested: dict = {"entityId": "ENT-C1"}
        for _ in range(12):
            nested = {"$not": nested}
        _sql(onto, nested)


@pytest.mark.parametrize(
    ("where", "expected"),
    [
        ({"status": "NEW"}, True),
        ({"status": {"$in": ["NEW", "IN_REVIEW"]}}, True),
        ({"modelScore": {"$gte": 0.8, "$lt": 0.9}}, True),
        ({"modelScore": {"$gt": 0.9}}, False),
        ({"$or": [{"status": "CLOSED"}, {"period": 5}]}, True),
        ({"$not": {"priority": "HIGH"}}, False),
        ({"caseId": {"$isNull": True}}, True),
        ({"alertId": {"$startsWith": "AL-5-"}}, True),
        ({"ruleNames": {"$containsAnyTerm": "structuring funnel"}}, True),
        ({"modelScore": None}, False),
    ],
)
def test_in_memory_matcher(onto, where, expected):
    obj = {
        "status": "NEW",
        "modelScore": 0.85,
        "period": 5,
        "priority": "HIGH",
        "caseId": None,
        "alertId": "AL-5-C0000123",
        "ruleNames": "Structuring; Rapid movement",
    }
    assert match_in_memory(onto.object_type("Alert"), where, obj) is expected


def test_every_function_points_at_an_implementation_that_exists() -> None:
    import yaml

    from app.core.config import REPO_ROOT

    spec = yaml.safe_load((REPO_ROOT / "foundry/ontology/ontology.yaml").read_text())
    missing = [f["implementation"] for f in spec["functions"] if not (REPO_ROOT / f["implementation"]).is_file()]
    assert missing == []
