"""Story and scenario-summary contracts (S5 FR-501..507, FR-560)."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from nexus_contracts.api.scenarios import ScenarioList, ScenarioSummary
from nexus_contracts.common import AgentId
from nexus_contracts.scenario import ScenarioManifest, load_manifest
from nexus_contracts.scenario.manifest import AgentManifest
from nexus_contracts.scenario.story import DoneWhen, Story, StoryStep

REPO_ROOT = Path(__file__).resolve().parents[2]
SCENARIOS = REPO_ROOT / "data" / "scenarios"


@pytest.fixture(scope="module")
def raw() -> dict[str, Any]:
    return yaml.safe_load((SCENARIOS / "baseline-corroboration" / "manifest.yaml").read_text())


def step(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"id": "s1", "label": "Assess", "done_when": {"assessment": {}}}
    base.update(over)
    return base


def story(steps: list[dict[str, Any]] | None = None, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"headline": "Head", "beat": "Beat", "steps": steps or [step()]}
    base.update(over)
    return base


def test_done_when_requires_exactly_one_rule() -> None:
    with pytest.raises(ValidationError):
        DoneWhen.model_validate({})
    with pytest.raises(ValidationError):
        DoneWhen.model_validate(
            {"finding": {"about_all": ["ENT-ALPHA"]}, "assessment": {}},
        )
    assert DoneWhen.model_validate({"assessment": {}}).assessment is not None


def test_story_limits() -> None:
    Story.model_validate(story())
    with pytest.raises(ValidationError):
        Story.model_validate(story([step(id=f"s{i}") for i in range(7)]))
    with pytest.raises(ValidationError):
        Story.model_validate(story([step(id="a"), step(id="a")]))
    with pytest.raises(ValidationError):
        Story.model_validate(story(headline="x" * 121))
    with pytest.raises(ValidationError):
        Story.model_validate(story([step(label="x" * 81)]))


def test_step_evidence_id_only_with_show_me_evidence() -> None:
    StoryStep.model_validate(step(show_me="evidence", evidence_id="ev-1"))
    with pytest.raises(ValidationError):
        StoryStep.model_validate(step(show_me="graph", evidence_id="ev-1"))
    with pytest.raises(ValidationError):
        StoryStep.model_validate(step(evidence_id="ev-1"))


def test_story_entities_must_exist(raw: dict[str, Any]) -> None:
    ok = copy.deepcopy(raw)
    ok["story"] = story()
    ScenarioManifest.model_validate(ok)

    bad = copy.deepcopy(raw)
    bad["story"] = story([step(done_when={"finding": {"about_all": ["ENT-NOPE"]}})])
    with pytest.raises(ValidationError, match="ENT-NOPE"):
        ScenarioManifest.model_validate(bad)

    bad = copy.deepcopy(raw)
    bad["story"] = story(
        [step(done_when={"hidden_link": {"a": "ENT-ALPHA", "via": "ENT-NOPE", "b": "ENT-ALPHA"}})]
    )
    with pytest.raises(ValidationError, match="ENT-NOPE"):
        ScenarioManifest.model_validate(bad)

    bad = copy.deepcopy(raw)
    bad["story"] = story([step(show_me="evidence", evidence_id="ev-nope")])
    with pytest.raises(ValidationError, match="ev-nope"):
        ScenarioManifest.model_validate(bad)

    bad = copy.deepcopy(raw)
    bad["story"] = story([step(done_when={"retracted": {"evidence_id": "ev-nope"}})])
    with pytest.raises(ValidationError, match="ev-nope"):
        ScenarioManifest.model_validate(bad)


def test_agent_manifest_has_no_story() -> None:
    assert "story" not in AgentManifest.model_fields
    assert "story" in ScenarioManifest.model_fields


@pytest.mark.parametrize("scenario", sorted(p.name for p in SCENARIOS.iterdir() if p.is_dir()))
def test_manifest_without_story_is_valid(scenario: str) -> None:
    m = load_manifest(SCENARIOS / scenario)
    assert m.story is None or m.story.steps


def test_scenario_summary_shape() -> None:
    s = ScenarioSummary.model_validate(
        {
            "id": "baseline-corroboration",
            "version": "1.0.0",
            "objective": "o",
            "task_count": 3,
            "agents": [AgentId.SIGINT, AgentId.GEOINT, AgentId.ANALYSIS],
            "story": None,
            "entities": [{"id": "ENT-ALPHA", "type": "PERSON", "display_name": "A"}],
        }
    )
    assert s.entities[0].used_by is None
    assert ScenarioList(items=[s]).items[0].agents[0] is AgentId.SIGINT


def test_agent_projection_drops_story(raw: dict[str, Any]) -> None:
    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location(
        "gen_scenario", REPO_ROOT / "scripts" / "gen_scenario.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["gen_scenario"] = mod
    spec.loader.exec_module(mod)
    doc = copy.deepcopy(raw)
    doc["story"] = story()
    out = mod.ScenarioGenerator.render_agent_manifest(yaml.safe_dump(doc))
    assert b"story" not in out
