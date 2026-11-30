from __future__ import annotations

from nexus_analysis.checks import check_aliases, clean_edges, gap_lines
from nexus_analysis.schemas import AliasEdge, AnalysisLlmOutput
from nexus_contracts.common import AgentId

from .conftest import valid_output_for


def _out(**override) -> AnalysisLlmOutput:
    data = {"findings": [{"alias": a} for a in ("F1", "F2", "F3")]}
    return AnalysisLlmOutput.model_validate(valid_output_for(data, **override))


def test_check_aliases_flags_F99() -> None:
    assert check_aliases(_out(), 3) == []
    bad = _out(
        contradictions=[
            {"findings": ["F2", "F99"], "description": "d", "effect_on_confidence": "e"}
        ]
    )
    assert check_aliases(bad, 3) == ["F99"]
    edge = _out(proposed_edges=[{"type": "CONTRADICTS", "source": "F4", "target": "F1"}])
    assert check_aliases(edge, 3) == ["F4"]
    concl = valid_output_for({"findings": [{"alias": "F1"}, {"alias": "F0"}]})
    assert check_aliases(AnalysisLlmOutput.model_validate(concl), 3) == ["F0"]


def test_clean_edges_drops_self_unknown_duplicate_and_caps() -> None:
    def e(t, s, d):
        return AliasEdge(type=t, source=s, target=d)

    edges = [
        e("CORROBORATES", "F1", "F2"),
        e("CORROBORATES", "F1", "F1"),  # self-edge
        e("SUPPORTS", "F1", "F3"),  # unknown type
        e("CONTRADICTS", "F2", "F9"),  # out of range
        e("CORROBORATES", "F1", "F2"),  # duplicate
        e("CONTRADICTS", "F2", "F3"),
    ]
    kept, warnings = clean_edges(edges, 3)
    assert kept == [edges[0], edges[5]]
    assert len(warnings) == 4
    reasons = " | ".join(warnings)
    for word in ("self-edge", "unknown type", "outside F1..F3", "duplicate"):
        assert word in reasons

    many = [e("DERIVED_FROM", f"F{i}", f"F{j}") for i in range(1, 9) for j in range(1, 9) if i != j]
    assert len(many) == 56
    kept, warnings = clean_edges(many, 8)
    assert kept == many[:50]
    assert warnings == ["6 proposed edge(s) over the cap of 50 dropped"]


def test_gap_lines_exact_text() -> None:
    assert gap_lines([]) == []
    assert gap_lines([AgentId.SIGINT, AgentId.GEOINT]) == [
        "SIGINT agent did not complete; its source is missing from this assessment.",
        "GEOINT agent did not complete; its source is missing from this assessment.",
    ]


def test_llm_output_schema_is_strict_compatible() -> None:
    import json

    from nexus_shared.llm import strict_json_schema

    schema = strict_json_schema(AnalysisLlmOutput)
    text = json.dumps(schema)
    for keyword in ("pattern", "minimum", "maximum", "minLength", "maxLength", "minItems"):
        assert f'"{keyword}"' not in text

    def objects(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                yield node
            for v in node.values():
                yield from objects(v)
        elif isinstance(node, list):
            for v in node:
                yield from objects(v)

    for obj in objects(schema):
        assert obj["additionalProperties"] is False
        assert sorted(obj["required"]) == sorted(obj["properties"])
    assert set(schema["properties"]) == {
        "summary",
        "conclusions",
        "contradictions",
        "information_gaps",
        "follow_up_questions",
        "proposed_edges",
    }


def test_llm_output_rejects_raw_ids_and_bad_shapes() -> None:
    import pytest
    from pydantic import ValidationError

    data = {"findings": [{"alias": a} for a in ("F1", "F2")]}
    with pytest.raises(ValidationError):
        AnalysisLlmOutput.model_validate(
            valid_output_for(
                data,
                proposed_edges=[{"type": "CORROBORATES", "source": "fnd_x", "target": "F1"}],
            )
        )
    with pytest.raises(ValidationError):
        AnalysisLlmOutput.model_validate(valid_output_for(data, conclusions=[]))
    with pytest.raises(ValidationError):
        AnalysisLlmOutput.model_validate(
            valid_output_for(
                data,
                contradictions=[
                    {"findings": ["F1", "F1"], "description": "d", "effect_on_confidence": "e"}
                ],
            )
        )
