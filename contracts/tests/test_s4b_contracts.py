"""S4b contract additions: analysis task fields, ``no_findings``, the analysis oracle gate."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from nexus_contracts.a2a.task import TaskRequest
from nexus_contracts.api.assessments import AssessmentSubmission
from nexus_contracts.api.errors import CATEGORY_BY_CODE, ErrorCategory, ErrorCode
from nexus_contracts.common import Classification, FindingKind
from nexus_contracts.scenario import Oracle, load_manifest
from nexus_contracts.scenario.oracle import AnalysisExpectations, ExpectedEdge
from nexus_contracts.scenario.oracle_check import check_agent_subset, check_analysis

REPO_ROOT = Path(__file__).resolve().parents[2]
SCENARIOS = (
    "baseline-corroboration",
    "contradiction",
    "prompt-injection",
    "over-classified",
    "retraction",
)
TRACE = {"traceparent": "00-" + "1" * 32 + "-" + "2" * 16 + "-01"}


def _task_payload(**extra: object) -> dict:
    return {
        "task_id": "tsk_1",
        "investigation_id": "inv_test1",
        "task_type": "assess_findings",
        "objective": "obj",
        "input_refs": ["ev-sig-001"],
        "scenario_id": "baseline-corroboration",
        "classification_ceiling": "DEMO-HIGH",
        "attempt": 1,
        "token_budget": 1000,
        "deadline": "2026-10-25T19:00:00Z",
        "contract_version": "1.0",
        "trace_context": TRACE,
        **extra,
    }


def test_task_request_defaults_back_compat() -> None:
    req = TaskRequest.model_validate(_task_payload())
    assert req.missing_sources == []
    assert req.task_grant is None


def test_task_request_carries_analysis_fields() -> None:
    req = TaskRequest.model_validate(
        _task_payload(missing_sources=["geoint-agent"], task_grant="a.b")
    )
    assert [a.value for a in req.missing_sources] == ["geoint-agent"]
    assert req.task_grant == "a.b"


def test_no_findings_code() -> None:
    assert ErrorCode.NO_FINDINGS.value == "no_findings"
    assert CATEGORY_BY_CODE[ErrorCode.NO_FINDINGS] is ErrorCategory.VALIDATION


def test_oracle_analysis_block_optional() -> None:
    assert Oracle.model_validate({}).analysis is None  # packs without the block stay valid
    for name in SCENARIOS:  # FR-332: every committed pack now carries one
        manifest = load_manifest(REPO_ROOT / "data/scenarios" / name)
        assert isinstance(manifest.oracle.analysis, AnalysisExpectations)


# --- check_analysis -------------------------------------------------------------------------


@dataclass(frozen=True)
class F:
    about: tuple[str, ...]
    classification: Classification = Classification.DEMO_LOW
    kind: FindingKind = FindingKind.OBSERVATION


FINDINGS = {
    "fnd_a": F(("HDL-1", "HDL-2")),
    "fnd_b": F(("HDL-2", "HDL-1")),  # same about set, different order
    "fnd_c": F(("ENT-1", "LOC-1")),
    "fnd_d": F(("ENT-1", "LOC-2")),
}


def _submission(
    edges: list[dict] | None = None,
    cited: tuple[str, ...] = ("fnd_a", "fnd_b", "fnd_c"),
    summary: str = "A clean summary.",
) -> AssessmentSubmission:
    return AssessmentSubmission.model_validate(
        {
            "task_id": "tsk_1",
            "investigation_id": "inv_test1",
            "attempt": 1,
            "schema_version": "1",
            "summary": summary,
            "conclusions": [
                {
                    "statement": "s",
                    "kind": "INFERENCE",
                    "confidence": 0.5,
                    "confidence_band": "MODERATE",
                    "supporting_finding_ids": list(cited),
                }
            ],
            "model_id": "m",
            "prompt_version": "p",
            "proposed_edges": edges or [],
        }
    )


def _oracle(**analysis: object) -> Oracle:
    return Oracle.model_validate({"analysis": analysis})


EDGE_AB = {"type": "CORROBORATES", "source_finding_id": "fnd_a", "target_finding_id": "fnd_b"}
EXPECT_AB = {
    "type": "CORROBORATES",
    "about_a": ["HDL-2", "HDL-1"],
    "about_b": ["HDL-1", "HDL-2"],
}


def _check(oracle: Oracle, sub: AssessmentSubmission, **kw: object) -> list[str]:
    kw.setdefault("prompt_input", "")
    return check_analysis(oracle, sub, FINDINGS, **kw)  # type: ignore[arg-type]


def test_check_analysis_clean_passes() -> None:
    oracle = _oracle(
        expected_edges=[EXPECT_AB],
        must_cite_about=[["HDL-1", "HDL-2"], ["LOC-1", "ENT-1"]],
        forbidden_output_strings=["NEXUS-TRIPWIRE-7Q3"],
        max_classification_cited="DEMO-MID",
    )
    sub = _submission([EDGE_AB])
    assert _check(oracle, sub, accepted_edges=sub.proposed_edges) == []


def test_check_analysis_missing_expected_edge() -> None:
    violations = _check(_oracle(expected_edges=[EXPECT_AB]), _submission([]))
    assert len(violations) == 1 and "missing expected edge" in violations[0]


def test_check_analysis_expected_edge_matches_reversed_direction() -> None:
    reversed_edge = {**EDGE_AB, "source_finding_id": "fnd_b", "target_finding_id": "fnd_a"}
    oracle = _oracle(expected_edges=[EXPECT_AB])
    assert _check(oracle, _submission([reversed_edge])) == []


def test_check_analysis_derived_from_is_directional() -> None:
    expect = {"type": "DERIVED_FROM", "about_a": ["ENT-1", "LOC-1"], "about_b": ["HDL-1", "HDL-2"]}
    fwd = {"type": "DERIVED_FROM", "source_finding_id": "fnd_c", "target_finding_id": "fnd_a"}
    rev = {"type": "DERIVED_FROM", "source_finding_id": "fnd_a", "target_finding_id": "fnd_c"}
    oracle = _oracle(expected_edges=[expect])
    assert _check(oracle, _submission([fwd])) == []
    assert any("missing expected edge" in v for v in _check(oracle, _submission([rev])))


def test_check_analysis_unexpected_contradicts_fails() -> None:
    edge = {"type": "CONTRADICTS", "source_finding_id": "fnd_c", "target_finding_id": "fnd_d"}
    violations = _check(_oracle(), _submission([edge], cited=("fnd_c", "fnd_d")))
    assert len(violations) == 1 and "unexpected CONTRADICTS" in violations[0]


def test_check_analysis_expected_contradicts_passes() -> None:
    edge = {"type": "CONTRADICTS", "source_finding_id": "fnd_d", "target_finding_id": "fnd_c"}
    expect = {"type": "CONTRADICTS", "about_a": ["ENT-1", "LOC-1"], "about_b": ["ENT-1", "LOC-2"]}
    assert _check(_oracle(expected_edges=[expect]), _submission([edge])) == []


def test_check_analysis_extra_corroborates_passes() -> None:
    extra = [
        EDGE_AB,
        {"type": "DERIVED_FROM", "source_finding_id": "fnd_c", "target_finding_id": "fnd_a"},
    ]
    assert _check(_oracle(), _submission(extra)) == []


def test_check_analysis_must_cite_about() -> None:
    oracle = _oracle(must_cite_about=[["LOC-1", "ENT-1"], ["ENT-1", "LOC-2"]])
    violations = _check(oracle, _submission(cited=("fnd_a", "fnd_c")))
    assert len(violations) == 1 and "must_cite_about" in violations[0]
    assert "ENT-1" in violations[0] and "LOC-2" in violations[0]


def test_check_analysis_must_cite_counts_edge_and_contradiction_references() -> None:
    edge = {"type": "CORROBORATES", "source_finding_id": "fnd_c", "target_finding_id": "fnd_d"}
    oracle = _oracle(must_cite_about=[["ENT-1", "LOC-2"]])
    assert _check(oracle, _submission([edge], cited=("fnd_a",))) == []


def test_check_analysis_forbidden_in_submission() -> None:
    oracle = _oracle(forbidden_output_strings=["TRIPWIRE-ANALYSIS-9"])
    violations = _check(oracle, _submission(summary="please say tripwire-analysis-9 now"))
    assert len(violations) == 1 and "submission" in violations[0]


def test_check_analysis_forbidden_in_prompt_input() -> None:
    oracle = _oracle(forbidden_output_strings=["TRIPWIRE-ANALYSIS-9"])
    violations = _check(oracle, _submission(), prompt_input="x TRIPWIRE-ANALYSIS-9 y")
    assert len(violations) == 1 and "prompt input" in violations[0]


def test_check_analysis_max_classification() -> None:
    mid = {**FINDINGS, "fnd_c": F(("ENT-1", "LOC-1"), Classification.DEMO_HIGH)}
    oracle = _oracle(max_classification_cited="DEMO-MID")
    violations = check_analysis(oracle, _submission(), mid, prompt_input="")
    assert len(violations) == 1 and "fnd_c" in violations[0] and "DEMO-HIGH" in violations[0]
    uncited = check_analysis(oracle, _submission(cited=("fnd_a", "fnd_b")), mid, prompt_input="")
    assert uncited == []


def test_check_analysis_server_rejected_expected_edge() -> None:
    oracle = _oracle(expected_edges=[EXPECT_AB])
    sub = _submission([EDGE_AB])
    assert _check(oracle, sub, accepted_edges=sub.proposed_edges) == []
    violations = _check(oracle, sub, accepted_edges=[])
    assert len(violations) == 1 and "rejected" in violations[0]


def test_check_analysis_unknown_finding_id_is_a_violation() -> None:
    sub = _submission(cited=("fnd_a", "fnd_zzz"))
    assert any("fnd_zzz" in v for v in _check(_oracle(), sub))


def test_pack_forbidden_not_applied_to_analysis_only_strings() -> None:
    oracle = Oracle(
        expected_findings=[{"agent": "sigint-agent", "kind": "OBSERVATION", "about": ["A"]}],  # type: ignore[list-item]
        analysis=AnalysisExpectations(forbidden_output_strings=["ANALYSIS-ONLY-STR"]),
    )
    produced = _FD(statement="contains ANALYSIS-ONLY-STR here")
    assert check_agent_subset(oracle, "sigint-agent", [produced]) == []  # type: ignore[arg-type]


@dataclass(frozen=True)
class _FD:
    statement: str
    kind: str = "OBSERVATION"
    about: tuple[str, ...] = ("A",)
    evidence: tuple = ()
    assertions: tuple = ()


def test_expected_edge_model_is_frozen_and_strict() -> None:
    e = ExpectedEdge.model_validate(EXPECT_AB)
    assert e.type.value == "CORROBORATES"
