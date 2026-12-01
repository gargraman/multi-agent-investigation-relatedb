"""NFR-305: every committed analysis recording replays against the committed specialist recordings.

Analysis input is built from the specialists' findings, so an analysis recording is only valid
for the specialist recordings it was made over: re-recording a specialist changes the analysis
replay key and must fail loudly here (``replay_miss``), never at demo time.

For each pack, the full in-process stack (``scripts/inproc_stack.py``) runs on strict replay for
every agent. The test asserts that every committed recording of the pack (SIGINT, GEOINT,
analysis) is hit, with no miss and no repair call, that the investigation completes with an
assessment, and that the assessment still passes the analysis gate it was recorded under
(``check_analysis`` over the full findings map, with the analysis prompt input).

This is also the analysis half of the recordings guard: the S3b statement/reasoning guard in
``test_recordings_pass_guard.py`` is specialist-only, and analysis output has no such text guard
(its pipeline checks aliases and edges; ``check_analysis`` is its gate, FR-331a).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from nexus_contracts.api.assessments import AssessmentSubmission
from nexus_contracts.api.context import InvestigationContext
from nexus_contracts.api.states import InvestigationStatus
from nexus_contracts.api.states import OrchestratorTaskState as T
from nexus_contracts.common import AgentId
from nexus_contracts.scenario import load_manifest
from nexus_contracts.scenario.oracle_check import check_analysis
from nexus_shared.llm import ReplayLLMProvider, ReplayMissError
from nexus_shared.llm.keys import build_key_material, replay_key

REPO_ROOT = Path(__file__).resolve().parents[2]
REPLAY_ROOT = REPO_ROOT / "data" / "replay"
AGENTS = (AgentId.SIGINT, AgentId.GEOINT, AgentId.ANALYSIS)
PACKS = sorted(p.name for p in (REPLAY_ROOT / AgentId.ANALYSIS.value).iterdir() if p.is_dir())

sys.path.insert(0, str(REPO_ROOT / "scripts"))
from inproc_stack import run_investigation, stack  # noqa: E402


class Tracking:
    """Strict replay that remembers which recordings it served and every miss."""

    def __init__(self) -> None:
        self.inner = ReplayLLMProvider(REPLAY_ROOT)
        self.hits: set[Path] = set()
        self.misses: list[str] = []

    async def generate_structured(self, **kwargs: Any) -> Any:
        material = build_key_material(
            kwargs["key_context"],
            prompt_version=kwargs["prompt_version"],
            prompt_sha256=kwargs["prompt_sha256"],
            call_ordinal=kwargs["call_ordinal"],
            input_data=kwargs["input_data"],
        )
        ctx = kwargs["key_context"]
        try:
            result = await self.inner.generate_structured(**kwargs)
        except ReplayMissError:
            self.misses.append(f"{ctx.agent_id}/{ctx.scenario_id} ordinal {kwargs['call_ordinal']}")
            raise
        self.hits.add(REPLAY_ROOT / ctx.agent_id / ctx.scenario_id / f"{replay_key(material)}.json")
        return result


def test_every_analysis_pack_has_specialist_recordings() -> None:
    assert PACKS, "no analysis recordings found"
    for pack in PACKS:
        for agent in AGENTS:
            assert list((REPLAY_ROOT / agent.value / pack).glob("*.json")), f"{agent}/{pack}"


@pytest.mark.parametrize("pack", PACKS)
async def test_analysis_recordings_replay_against_specialist_recordings(
    pack: str, tmp_path: Path
) -> None:
    providers = {agent: Tracking() for agent in AGENTS}
    async with stack(tmp_path, providers=providers) as s:  # type: ignore[arg-type]
        inv = await run_investigation(s, pack, timeout_s=60)
        r = await s.client.get(f"/api/v1/investigations/{inv.id}/findings")
        assert r.status_code == 200, r.text
        findings = {f.id: f for f in InvestigationContext.model_validate(r.json()).findings}
        prompt_input = json.dumps(s.prompt_inputs(AgentId.ANALYSIS), sort_keys=True, default=str)
        uses = await s.graph(
            "MATCH (a:Assessment {id: $id})-[:USES_FINDING]->(f:Finding) RETURN f.id AS id",
            {"id": inv.assessment_id},
        )
        submissions = [  # what the analysis agent posted, edges included
            AssessmentSubmission.model_validate_json(body)
            for _, method, url_path, body in s.router.log
            if (method, url_path) == ("POST", "/v1/assessments")
        ]

    misses = [m for p in providers.values() for m in p.misses]
    assert misses == [], f"replay_miss (stale recording, NFR-305): {misses}"
    for agent, provider in providers.items():
        committed = set((REPLAY_ROOT / agent.value / pack).glob("*.json"))
        assert provider.hits == committed, f"{agent}/{pack}: unused or unmatched recordings"

    assert inv.status is InvestigationStatus.COMPLETED, (inv.status, inv.status_reason)
    for task in inv.tasks:
        assert task.status is T.COMPLETED, (task.agent_id, task.error_code)
        assert task.usage is not None and task.usage.llm_calls == 1  # primary hit, no repair
    assert inv.assessment_id is not None and uses
    [submission] = submissions

    # The assessment still passes the gate it was recorded under (FR-331a), ids included.
    oracle = load_manifest(REPO_ROOT / "data" / "scenarios" / pack).oracle
    assert check_analysis(oracle, submission, findings, prompt_input=prompt_input) == []
    assert {u["id"] for u in uses} <= findings.keys()
