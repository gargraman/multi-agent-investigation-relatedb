from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from nexus_contracts.a2a.task import TaskRequest, TaskUsage
from nexus_contracts.api.context import ContextFinding, InvestigationContext
from nexus_contracts.scenario.manifest import AgentManifest
from nexus_shared.llm import LLMOutputInvalidError, LLMResult, ReplayKeyContext, TokenBudget
from nexus_shared.llm.schema import OutputParseError, parse_output

ROOT = Path(__file__).resolve().parents[3]
AGENT_MANIFESTS = ROOT / "data/agent-manifests"
FIXTURES = ROOT / "data/fixtures"
SCENARIO = "contradiction"
GRANT = "eyJwYXlsb2FkIjoidGVzdCJ9.c2lnbmF0dXJlLXRlc3Q"

# Evidence summaries an agent wrote; they must never reach the prompt (FR-305).
SUMMARY_SIGINT = "Synthetic call log ev-sig-001: 3 contacts, 2026-10-12 to 2026-10-14."
SUMMARY_GEO_A = "Synthetic sighting log ev-geo-001: 2 observations, 2026-10-12 to 2026-10-12."
SUMMARY_GEO_B = "Synthetic sighting log ev-geo-002: 2 observations, 2026-10-12 to 2026-10-12."
SHA = "a" * 64

T0 = datetime(2026, 10, 12, 7, 0, tzinfo=UTC)


def _evidence(evidence_id: str, summary: str) -> dict:
    owner = "sigint-agent" if evidence_id.startswith("ev-sig") else "geoint-agent"
    return {
        "evidence_id": evidence_id,
        "sha256": SHA,
        "summary": summary,
        "owner_node_id": owner,
        "status": "ACTIVE",
    }


def manifest() -> AgentManifest:
    return AgentManifest.model_validate_json((AGENT_MANIFESTS / f"{SCENARIO}.json").read_text())


def _finding(fid: str, **kw: Any) -> ContextFinding:
    body: dict[str, Any] = {
        "id": fid,
        "kind": "OBSERVATION",
        "status": "ACTIVE",
        "statement": "",
        "confidence": 0.8,
        "confidence_band": "HIGH",
        "classification": "DEMO-LOW",
        "source_node_id": "geoint-agent",
        "task_id": "tsk_spec1",
        "attempt": 1,
        "model_id": "fake-model",
        "prompt_version": "geoint-classify@1.0.0",
        "valid_from": T0.isoformat(),
        "valid_until": (T0 + timedelta(hours=1)).isoformat(),
        "about": [],
        "evidence": [],
        "assertions": [],
        "created_at": (T0 + timedelta(days=30)).isoformat(),
    }
    body.update(kw)
    return ContextFinding.model_validate(body)


def findings(prefix: str = "fnd_") -> list[ContextFinding]:
    """Three findings: a SIGINT contact link and two conflicting GEOINT placements."""
    w = {"valid_from": T0.isoformat(), "valid_until": (T0 + timedelta(hours=1)).isoformat()}
    return [
        _finding(
            f"{prefix}sig1",
            statement="HDL-ALPHA-1 and HDL-CHARLIE-1 were in repeated contact.",
            source_node_id="sigint-agent",
            prompt_version="sigint-classify@1.0.0",
            about=["HDL-ALPHA-1", "HDL-CHARLIE-1"],
            evidence=[_evidence("ev-sig-001", SUMMARY_SIGINT)],
            assertions=[
                {
                    "type": "LINKED_TO",
                    "subject": "HDL-ALPHA-1",
                    "object": "HDL-CHARLIE-1",
                    "link_type": "CONTACT",
                    **w,
                }
            ],
        ),
        _finding(
            f"{prefix}geoA",
            statement="ENT-ALPHA was observed at LOC-GRID-02.",
            confidence=0.7,
            about=["ENT-ALPHA", "LOC-GRID-02"],
            evidence=[_evidence("ev-geo-001", SUMMARY_GEO_A)],
            assertions=[
                {"type": "PLACED_AT", "subject": "ENT-ALPHA", "location": "LOC-GRID-02", **w}
            ],
        ),
        _finding(
            f"{prefix}geoB",
            statement="ENT-ALPHA was observed at LOC-GRID-21.",
            confidence=0.7,
            about=["ENT-ALPHA", "LOC-GRID-21"],
            evidence=[_evidence("ev-geo-002", SUMMARY_GEO_B)],
            assertions=[
                {"type": "PLACED_AT", "subject": "ENT-ALPHA", "location": "LOC-GRID-21", **w}
            ],
        ),
    ]


def context(items: list[ContextFinding] | None = None) -> InvestigationContext:
    return InvestigationContext(
        investigation_id="inv_test1",
        status="ANALYZING",
        findings=findings() if items is None else items,
    )


class FakeContext:
    """A :class:`~nexus_shared.agent.spec.ContextReader` returning a fixed context or raising."""

    def __init__(self, result: InvestigationContext | Exception) -> None:
        self.result = result
        self.calls = 0

    async def get_context(self) -> InvestigationContext:
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def make_request(**kw: Any) -> TaskRequest:
    body: dict[str, Any] = {
        "task_id": "tsk_ana1",
        "investigation_id": "inv_test1",
        "task_type": "assess_findings",
        "objective": manifest().objective,
        "input_refs": [],
        "scenario_id": SCENARIO,
        "classification_ceiling": "DEMO-MID",
        "attempt": 1,
        "token_budget": 20000,
        "deadline": (datetime.now(UTC) + timedelta(seconds=240)).isoformat(),
        "contract_version": "1.0",
        "trace_context": {"traceparent": "00-" + "1" * 32 + "-" + "2" * 16 + "-01"},
        "missing_sources": [],
        "task_grant": GRANT,
    }
    body.update(kw)
    return TaskRequest.model_validate(body)


def aliases_in(input_data: dict[str, Any]) -> list[str]:
    return [f["alias"] for f in input_data["findings"]]


def valid_output_for(input_data: dict[str, Any], **override: Any) -> dict[str, Any]:
    """A clean output citing every finding in the input, with one CORROBORATES edge."""
    aliases = aliases_in(input_data)
    body: dict[str, Any] = {
        "summary": "Two placements of one subject conflict; a contact link is reported.",
        "conclusions": [
            {
                "statement": "The subject's location in the window is disputed.",
                "kind": "INFERENCE",
                "confidence": 0.5,
                "confidence_band": "MODERATE",
                "supporting_findings": aliases[:2],
                "limitations": ["Synthetic data only."],
            }
        ],
        "contradictions": [],
        "information_gaps": ["No third placement source."],
        "follow_up_questions": ["Is there a later sighting?"],
        "proposed_edges": [
            {"type": "CORROBORATES", "source": aliases[0], "target": aliases[1]},
        ],
    }
    body.update(override)
    return body


class ScriptedProvider:
    """Deterministic test double at the provider boundary (same shape as GEOINT's). Each response
    is a callable of the provider input, a dict/str validated like a real provider's output, or an
    exception instance. The last response repeats when the script runs out."""

    def __init__(self, *responses: Any, usage: tuple[int, int] = (100, 50)) -> None:
        self.responses = list(responses)
        self.usage = usage
        self.calls: list[dict[str, Any]] = []

    async def generate_structured(
        self,
        *,
        task: str,
        instructions: str,
        prompt_version: str,
        prompt_sha256: str,
        input_data: dict[str, Any],
        output_schema: type[BaseModel],
        budget: TokenBudget,
        call_ordinal: int,
        key_context: ReplayKeyContext,
    ) -> LLMResult:
        self.calls.append(
            {
                "task": task,
                "instructions": instructions,
                "input_data": input_data,
                "call_ordinal": call_ordinal,
                "key_context": key_context,
            }
        )
        item = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(item, Exception):
            raise item
        if callable(item):
            item = item(input_data)
        usage = TaskUsage(input_tokens=self.usage[0], output_tokens=self.usage[1], llm_calls=1)
        try:
            out = parse_output(output_schema, item)
        except OutputParseError as exc:
            raise LLMOutputInvalidError(
                exc.reason, usage=usage, model_id="fake-model", raw_response=exc.raw
            ) from None
        return LLMResult(output=out, usage=usage, model_id="fake-model", latency_ms=1)
