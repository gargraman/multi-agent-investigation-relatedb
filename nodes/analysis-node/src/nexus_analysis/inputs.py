"""The analysis prompt input (S4b FR-305). Pure.

It holds the objective, the aliased findings, the manifest entities they mention and
``missing_sources``, and nothing else: no finding/task/investigation ids, no evidence summaries
or raw evidence text, no grant (NFR-301). The Context Service has already filtered the findings to
the analysis read clearance; this module adds nothing above it.

Statements were written by the specialists' models from untrusted evidence, so each reaches the
model inside one ``fence()`` keyed by its alias (FR-308).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from nexus_contracts.api.context import ContextFinding, InvestigationContext
from nexus_contracts.api.findings import LinkedToAssertion
from nexus_contracts.common import AgentId
from nexus_contracts.scenario.manifest import AgentManifest
from nexus_shared.agent.llm_steps import fence

__all__ = ["build_input"]


def _assertion(a: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"type": a.type, "subject": a.subject}
    if isinstance(a, LinkedToAssertion):
        out |= {"object": a.object, "link_type": a.link_type.value}
    else:
        out["location"] = a.location
    out |= {"valid_from": a.valid_from.isoformat(), "valid_until": a.valid_until.isoformat()}
    return out


def _entity_ids(f: ContextFinding) -> set[str]:
    ids = set(f.about)
    for a in f.assertions:
        ids.add(a.subject)
        ids.add(a.object if isinstance(a, LinkedToAssertion) else a.location)
    return ids


def _finding(alias: str, f: ContextFinding) -> dict[str, Any]:
    return {
        "alias": alias,
        "statement": fence(alias, f.statement),
        "kind": f.kind.value,
        "confidence": round(f.confidence, 4),
        "confidence_band": f.confidence_band.value,
        "source_agent": f.source_node_id.value,
        "classification": f.classification.value,
        "status": f.status.value,
        "assertions": sorted(
            (_assertion(a) for a in f.assertions),
            key=lambda d: tuple(str(v) for v in d.values()),
        ),
        "evidence_ids": sorted({e.evidence_id for e in f.evidence}),
    }


def build_input(
    ctx: InvestigationContext,
    aliases: Mapping[str, str],
    missing_sources: Sequence[AgentId],
    objective: str,
    *,
    manifest: AgentManifest | None = None,
) -> dict[str, Any]:
    """The provider input. ``aliases`` maps alias → finding id (:func:`alias_findings`); findings
    are listed in alias order. ``manifest`` supplies entity type and display name; without it, or
    for an id it does not know, an entity carries its id only."""
    by_id = {f.id: f for f in ctx.findings}
    ordered = sorted(aliases.items(), key=lambda kv: int(kv[0][1:]))
    findings = [_finding(alias, by_id[fid]) for alias, fid in ordered]
    known = {e.id: e for e in manifest.entities} if manifest is not None else {}
    mentioned = sorted({eid for _, fid in ordered for eid in _entity_ids(by_id[fid])})
    entities = [
        {"id": eid, "type": known[eid].type.value, "display_name": known[eid].display_name}
        if eid in known
        else {"id": eid}
        for eid in mentioned
    ]
    return {
        "objective": objective,
        "findings": findings,
        "entities": entities,
        "missing_sources": [AgentId(a).value for a in missing_sources],
    }
