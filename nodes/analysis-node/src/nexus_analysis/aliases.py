"""Finding aliases ``F1…Fn`` (S4b FR-304, ADR-006 E1).

The model never sees a finding id. Findings are numbered in ascending order of
``sha256(canonical_json(content))``, where content is what the finding *says* (statement, kind,
confidence, band, classification, source agent, assertions, evidence refs), never its id or
timestamps. So the same findings give the same aliases, and the same replay key, across runs and
across fresh finding ids.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from typing import Any

from nexus_contracts.api.context import ContextFinding
from nexus_shared.llm import canonical_json

__all__ = ["alias_findings", "finding_content"]


def finding_content(f: ContextFinding) -> dict[str, Any]:
    """The id- and timestamp-free content a finding's alias is derived from. Lists are sorted so
    the graph's read order cannot move an alias."""
    assertions = [a.model_dump(mode="json") for a in f.assertions]
    evidence = [{"evidence_id": e.evidence_id, "sha256": e.sha256} for e in f.evidence]
    return {
        "statement": f.statement,
        "kind": f.kind.value,
        "confidence": round(f.confidence, 4),
        "confidence_band": f.confidence_band.value,
        "classification": f.classification.value,
        "source_agent_id": f.source_node_id.value,
        "assertions": sorted(assertions, key=canonical_json),
        "evidence": sorted(evidence, key=canonical_json),
    }


def _digest(f: ContextFinding) -> str:
    return hashlib.sha256(canonical_json(finding_content(f)).encode("utf-8")).hexdigest()


def alias_findings(findings: Sequence[ContextFinding]) -> tuple[dict[str, str], dict[str, str]]:
    """``(alias → id, id → alias)``. Two findings with identical hashed content tie on the
    digest. ``status`` (not hashed, but in the prompt input) breaks the tie next, so fresh ids
    cannot reorder the prompt (NFR-302); the id breaks only a tie between findings that are
    identical in the prompt too."""
    ordered = sorted(findings, key=lambda f: (_digest(f), f.status.value, f.id))
    alias_to_id = {f"F{i}": f.id for i, f in enumerate(ordered, start=1)}
    return alias_to_id, {fid: alias for alias, fid in alias_to_id.items()}
