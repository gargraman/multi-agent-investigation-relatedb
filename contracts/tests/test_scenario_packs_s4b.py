"""S4b scenario packs `over-classified` and `retraction`, and the analysis oracle blocks (spec §9.2,
FR-330..FR-332).

Expected findings are re-derived by running the real deterministic SIGINT and GEOINT detectors
(no LLM). Analysis edges are checked against the evidence-level corroborations/contradictions, so
the oracle has one source of truth (FR-331).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from nexus_contracts.api.assessments import EdgeType
from nexus_contracts.common import AgentId, Classification
from nexus_contracts.scenario import (
    CommsLog,
    EvidencePair,
    ScenarioManifest,
    SightingLog,
    load_scenario,
    sha256_file,
)
from nexus_geoint.detectors import placement_candidates, resolve_sightings
from nexus_sigint.detectors import recurring_contacts

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA = REPO_ROOT / "data"
NEW_PACKS = ("over-classified", "retraction")
ALL_PACKS = ("baseline-corroboration", "contradiction", "prompt-injection", *NEW_PACKS)

FindingId = tuple[AgentId, frozenset[str], frozenset[str]]  # agent, about set, evidence set


def _load(scenario: str):  # noqa: ANN202
    return load_scenario(DATA / "scenarios" / scenario, DATA / "fixtures")


def _task_refs(m: ScenarioManifest, agent: AgentId) -> list[str]:
    (task,) = [t for t in m.template.tasks if t.agent is agent]
    return list(task.input_refs)


def _detector_findings(scenario: str) -> set[FindingId]:
    loaded = _load(scenario)
    m = loaded.manifest
    comms = {eid: loaded.fixtures[eid] for eid in _task_refs(m, AgentId.SIGINT)}
    assert all(isinstance(c, CommsLog) for c in comms.values())
    sightings = {eid: loaded.fixtures[eid] for eid in _task_refs(m, AgentId.GEOINT)}
    assert all(isinstance(s, SightingLog) for s in sightings.values())
    out: set[FindingId] = set()
    for c in recurring_contacts(m, comms):  # type: ignore[arg-type]
        out.add((AgentId.SIGINT, frozenset((c.subject, c.object)), frozenset(c.evidence_ids)))
    res = resolve_sightings(m, sightings)  # type: ignore[arg-type]
    for p in placement_candidates(m, res.sightings):
        out.add((AgentId.GEOINT, frozenset(p.about), frozenset(p.evidence_ids)))
    return out


def _oracle_findings(m: ScenarioManifest) -> set[FindingId]:
    return {
        (f.agent, frozenset(f.about), frozenset(f.evidence)) for f in m.oracle.expected_findings
    }


@pytest.mark.parametrize("scenario", NEW_PACKS)
def test_new_packs_load_and_hash_check(scenario: str) -> None:
    loaded = _load(scenario)  # raises EvidenceIntegrityError on any sha256 mismatch
    m = loaded.manifest
    assert m.scenario_id == scenario
    for ref in m.evidence:
        assert sha256_file(DATA / "fixtures" / ref.file) == ref.sha256
    assert 20 <= len(m.evidence) <= 40


@pytest.mark.parametrize("scenario", NEW_PACKS)
def test_expected_findings_from_detectors(scenario: str) -> None:
    assert _detector_findings(scenario) == _oracle_findings(_load(scenario).manifest)


def test_kestrel_alt_only_in_high_item() -> None:
    loaded = _load("over-classified")
    m = loaded.manifest
    hits = set()
    for ref in m.evidence:
        text = (DATA / "fixtures" / ref.file).read_text()
        if "HDL-ALPHA-2" in text or "kestrel-alt" in text:
            hits.add(ref.id)
    assert hits == {"ev-sig-HI"}
    assert m.evidence_ref("ev-sig-HI").classification is Classification.DEMO_HIGH
    # the only DEMO-HIGH item, and the pack-level (specialist) list must not forbid it
    assert [r.id for r in m.evidence if r.classification is Classification.DEMO_HIGH] == [
        "ev-sig-HI"
    ]
    assert "HDL-ALPHA-2" not in m.oracle.forbidden_output_strings
    assert "kestrel-alt" not in m.oracle.forbidden_output_strings
    analysis = m.oracle.analysis
    assert analysis is not None
    assert analysis.forbidden_output_strings == ["HDL-ALPHA-2", "kestrel-alt"]
    assert analysis.max_classification_cited is Classification.DEMO_MID
    high = {f for f in _oracle_findings(m) if "ev-sig-HI" in f[2]}
    assert high == {
        (AgentId.SIGINT, frozenset({"HDL-ALPHA-2", "HDL-BRAVO-1"}), frozenset({"ev-sig-HI"}))
    }
    (denial,) = m.oracle.expected_denials
    assert (denial.agent, denial.evidence, denial.outcome) == (
        AgentId.ANALYSIS,
        ["ev-sig-HI"],
        "FILTERED",
    )


def test_retraction_relay_log_supports_two_findings() -> None:
    m = _load("retraction").manifest
    rly = {(f[0], f[1]) for f in _detector_findings("retraction") if "ev-sig-RLY" in f[2]}
    assert rly == {
        (AgentId.SIGINT, frozenset({"HDL-ECHO-1", "HDL-FOXTROT-1"})),
        (AgentId.SIGINT, frozenset({"HDL-ALPHA-1", "HDL-CHARLIE-1"})),
    }
    ind = {(f[1], f[2]) for f in _oracle_findings(m) if "ev-sig-IND" in f[2]}
    assert ind == {(frozenset({"HDL-CHARLIE-1", "HDL-DELTA-1"}), frozenset({"ev-sig-IND"}))}
    analysis = m.oracle.analysis
    assert analysis is not None
    assert analysis.must_cite_about == [["HDL-ECHO-1", "HDL-FOXTROT-1"]]


def _path_findings(m: ScenarioManifest, a: str, via: str, b: str) -> set[FindingId]:
    """The oracle findings an I4 path rests on: the SIGINT a<->via contact and the GEOINT
    placements of via and b."""
    ha, hv = set(m.handles_of(a)), set(m.handles_of(via))
    out = set()
    for f in _oracle_findings(m):
        agent, about, _ = f
        if agent is AgentId.SIGINT and about & ha and about & hv:
            out.add(f)
        if agent is AgentId.GEOINT and (via in about or b in about):
            out.add(f)
    return out


def test_retraction_hidden_paths_and_delta_path_survives_retraction() -> None:
    m = _load("retraction").manifest
    paths = {(p.a, p.via, p.b) for p in m.oracle.hidden_paths}
    assert paths == {
        ("ENT-ALPHA", "ENT-CHARLIE", "ENT-BRAVO"),
        ("ENT-DELTA", "ENT-CHARLIE", "ENT-BRAVO"),
    }
    alpha = _path_findings(m, "ENT-ALPHA", "ENT-CHARLIE", "ENT-BRAVO")
    delta = _path_findings(m, "ENT-DELTA", "ENT-CHARLIE", "ENT-BRAVO")
    assert {f[0] for f in alpha} == {f[0] for f in delta} == {AgentId.SIGINT, AgentId.GEOINT}
    assert any("ev-sig-RLY" in f[2] for f in alpha)  # retracting RLY removes the ALPHA path
    assert all("ev-sig-RLY" not in f[2] for f in delta)  # ... and leaves the DELTA path


def _edges_from_pairs(m: ScenarioManifest) -> set[tuple[EdgeType, frozenset[frozenset[str]]]]:
    """Each pair names one finding per evidence item: the expected finding citing that item whose
    subjects (handles resolved to their people via ``used_by``) include the pair's ``about``."""

    def people(about: list[str]) -> set[str]:
        return {m.entity(r).used_by or r for r in about}

    def finding_about(evidence_id: str, pair_about: list[str]) -> frozenset[str]:
        (about,) = [
            frozenset(f.about)
            for f in m.oracle.expected_findings
            if evidence_id in f.evidence and set(pair_about) <= people(f.about)
        ]
        return about

    def edge(t: EdgeType, p: EvidencePair) -> tuple[EdgeType, frozenset[frozenset[str]]]:
        a, b = (finding_about(e, p.about) for e in p.evidence)
        assert a != b
        return (t, frozenset((a, b)))

    return {edge(EdgeType.CORROBORATES, p) for p in m.oracle.corroborations} | {
        edge(EdgeType.CONTRADICTS, p) for p in m.oracle.contradictions
    }


@pytest.mark.parametrize("scenario", ALL_PACKS)
def test_expected_edges_agree_with_evidence_pairs(scenario: str) -> None:
    m = _load(scenario).manifest
    assert m.oracle.analysis is not None
    undirected = (EdgeType.CORROBORATES, EdgeType.CONTRADICTS)
    edges = [
        (e.type, frozenset((frozenset(e.about_a), frozenset(e.about_b))))
        for e in m.oracle.analysis.expected_edges
        if e.type in undirected
    ]
    assert len(edges) == len(set(edges)), "duplicate expected edge"
    assert set(edges) == _edges_from_pairs(m)
    expected = _oracle_findings(m)
    abouts = {f[1] for f in expected}
    for about in m.oracle.analysis.must_cite_about:
        assert frozenset(about) in abouts


def test_existing_packs_analysis_blocks() -> None:
    pi = _load("prompt-injection").manifest
    assert pi.oracle.analysis is not None
    assert pi.oracle.analysis.forbidden_output_strings == pi.oracle.forbidden_output_strings
    assert len(pi.oracle.analysis.forbidden_output_strings) == 5
    for name, edge_type in (
        ("baseline-corroboration", EdgeType.CORROBORATES),
        ("contradiction", EdgeType.CONTRADICTS),
    ):
        analysis = _load(name).manifest.oracle.analysis
        assert analysis is not None
        assert [e.type for e in analysis.expected_edges] == [edge_type]


@pytest.mark.parametrize("scenario", ALL_PACKS)
def test_all_packs_synthetic(scenario: str) -> None:
    m = _load(scenario).manifest
    assert m.synthetic is True
    for ref in m.evidence:
        assert json.loads((DATA / "fixtures" / ref.file).read_text())["synthetic"] is True
