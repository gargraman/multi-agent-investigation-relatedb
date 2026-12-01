from __future__ import annotations

import json

from nexus_analysis.aliases import alias_findings
from nexus_analysis.inputs import build_input
from nexus_contracts.common import AgentId
from nexus_shared.agent.llm_steps import FENCE_CLOSE, FENCE_OPEN

from .conftest import (
    GRANT,
    SUMMARY_GEO_A,
    SUMMARY_GEO_B,
    SUMMARY_SIGINT,
    context,
    manifest,
)


def _input(missing=()):
    ctx = context()
    a2i, _ = alias_findings(ctx.findings)
    return build_input(ctx, a2i, list(missing), "Find the subject.", manifest=manifest()), a2i


def test_input_has_no_ids_no_evidence_text_no_grant() -> None:
    data, _ = _input([AgentId.GEOINT])
    text = json.dumps(data)
    assert "fnd_" not in text
    assert "tsk_" not in text and "inv_" not in text
    for summary in (SUMMARY_SIGINT, SUMMARY_GEO_A, SUMMARY_GEO_B):
        assert summary not in text
    assert "summary" not in text
    assert GRANT not in text and "grant" not in text


def test_input_holds_fr305_fields() -> None:
    data, a2i = _input([AgentId.GEOINT])
    assert set(data) == {"objective", "findings", "entities", "missing_sources"}
    assert data["objective"] == "Find the subject."
    assert data["missing_sources"] == ["geoint-agent"]
    assert [f["alias"] for f in data["findings"]] == ["F1", "F2", "F3"]
    f = next(x for x in data["findings"] if x["source_agent"] == "sigint-agent")
    assert set(f) == {
        "alias",
        "statement",
        "kind",
        "confidence",
        "confidence_band",
        "source_agent",
        "classification",
        "status",
        "assertions",
        "evidence_ids",
    }
    assert f["statement"].startswith(FENCE_OPEN) and f["statement"].endswith(FENCE_CLOSE)
    assert f"id={f['alias']}" in f["statement"]
    assert f["evidence_ids"] == ["ev-sig-001"]
    assert f["assertions"][0]["type"] == "LINKED_TO"
    assert isinstance(f["assertions"][0]["valid_from"], str)
    ents = {e["id"]: e for e in data["entities"]}
    assert set(ents) == {"HDL-ALPHA-1", "HDL-CHARLIE-1", "ENT-ALPHA", "LOC-GRID-02", "LOC-GRID-21"}
    assert ents["ENT-ALPHA"] == {
        "id": "ENT-ALPHA",
        "type": "PERSON",
        "display_name": "Subject ALPHA",
    }
    assert [e["id"] for e in data["entities"]] == sorted(ents)


def test_input_is_deterministic_across_fresh_ids() -> None:
    from .conftest import findings

    a = context()
    b = context(list(reversed(findings(prefix="fnd_other"))))
    da = build_input(a, alias_findings(a.findings)[0], [], "x", manifest=manifest())
    db = build_input(b, alias_findings(b.findings)[0], [], "x", manifest=manifest())
    assert json.dumps(da, sort_keys=True) == json.dumps(db, sort_keys=True)
