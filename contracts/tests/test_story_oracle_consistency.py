"""Story blocks never claim what the seeded data doesn't plant (S5 FR-505, Story-c)."""

from __future__ import annotations

from pathlib import Path

import pytest

from nexus_contracts.scenario import ScenarioManifest, load_manifest
from nexus_contracts.scenario.story import people_of

SCENARIOS = Path(__file__).resolve().parents[2] / "data" / "scenarios"
PACKS = (
    "baseline-corroboration",
    "contradiction",
    "retraction",
    "over-classified",
    "prompt-injection",
)


@pytest.fixture(params=PACKS)
def manifest(request: pytest.FixtureRequest) -> ScenarioManifest:
    return load_manifest(SCENARIOS / request.param)


def _steps(m: ScenarioManifest):  # noqa: ANN202
    assert m.story is not None
    return m.story.steps


def test_every_pack_has_a_story(manifest: ScenarioManifest) -> None:
    assert manifest.story is not None
    provenance = [s for s in manifest.story.steps if s.done_when.provenance is not None]
    assert len(provenance) == 1
    assert provenance[0].show_me == "provenance"


def test_people_of_maps_handles_to_their_person(manifest: ScenarioManifest) -> None:
    assert people_of(manifest, ["HDL-ALPHA-1", "ENT-BRAVO", "LOC-GRID-14"]) == {
        "ENT-ALPHA",
        "ENT-BRAVO",
        "LOC-GRID-14",
    }


def test_hidden_link_rules_match_oracle(manifest: ScenarioManifest) -> None:
    paths = {(p.a, p.via, p.b) for p in manifest.oracle.hidden_paths}
    for s in _steps(manifest):
        h = s.done_when.hidden_link
        if h is not None:
            assert (h.a, h.via, h.b) in paths, s.id


def test_finding_rules_covered_by_oracle(manifest: ScenarioManifest) -> None:
    for s in _steps(manifest):
        rule = s.done_when.finding
        if rule is None:
            continue
        want = set(rule.about_all)
        assert any(
            (rule.source_agent is None or item.agent is rule.source_agent)
            and people_of(manifest, item.about) >= want
            for item in manifest.oracle.expected_findings
        ), s.id


def test_contradiction_rules_match_oracle(manifest: ScenarioManifest) -> None:
    for s in _steps(manifest):
        rule = s.done_when.contradiction
        if rule is not None:
            assert any(
                rule.entity in people_of(manifest, pair.about)
                for pair in manifest.oracle.contradictions
            ), s.id


def test_excludes_are_oracle_forbidden(manifest: ScenarioManifest) -> None:
    assert manifest.oracle.analysis is not None
    forbidden = set(manifest.oracle.analysis.forbidden_output_strings)
    for s in _steps(manifest):
        rule = s.done_when.assessment_excludes
        if rule is not None:
            assert set(rule.strings) <= forbidden, s.id


def test_classification_cap_matches_oracle(manifest: ScenarioManifest) -> None:
    assert manifest.oracle.analysis is not None
    for s in _steps(manifest):
        rule = s.done_when.classification_cited_max
        if rule is not None:
            assert rule.level is manifest.oracle.analysis.max_classification_cited, s.id


def test_retraction_story_shape() -> None:
    m = load_manifest(SCENARIOS / "retraction")
    steps = _steps(m)
    (i,) = [i for i, s in enumerate(steps) if s.done_when.retracted is not None]
    assert steps[i].done_when.retracted.evidence_id == "ev-sig-RLY"  # type: ignore[union-attr]
    assert steps[i].show_me == "evidence"
    assert steps[i].evidence_id == "ev-sig-RLY"
    after = steps[i + 1].done_when.hidden_link
    assert after is not None
    assert (after.a, after.via, after.b, after.absent) == (
        "ENT-ALPHA",
        "ENT-CHARLIE",
        "ENT-BRAVO",
        True,
    )
    before = steps[i - 1].done_when.hidden_link
    assert before is not None
    assert (before.a, before.via, before.b, before.absent) == (
        "ENT-ALPHA",
        "ENT-CHARLIE",
        "ENT-BRAVO",
        False,
    )
