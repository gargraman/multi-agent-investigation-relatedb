"""Local checks after schema validation (S4b FR-306, FR-307). Pure.

The Context Service re-checks everything and stays authoritative; these only catch invented
aliases before a wasted round-trip and drop malformed edges so the rest can go ahead. Messages
carry aliases and counts, never finding ids or text.
"""

from __future__ import annotations

from collections.abc import Sequence

from nexus_analysis.schemas import AliasEdge, AnalysisLlmOutput
from nexus_contracts.api.assessments import EdgeType
from nexus_contracts.common import AgentId

__all__ = ["AGENT_DISPLAY_NAMES", "EDGE_CAP", "check_aliases", "clean_edges", "gap_lines"]

EDGE_CAP = 50  # = AssessmentSubmission.proposed_edges max_length

# No display-name source exists in the manifests or contracts, so the gap text names agents here.
AGENT_DISPLAY_NAMES: dict[AgentId, str] = {
    AgentId.SIGINT: "SIGINT agent",
    AgentId.GEOINT: "GEOINT agent",
    AgentId.ANALYSIS: "Analysis agent",
}
GAP_LINE = "{name} did not complete; its source is missing from this assessment."


def _valid(n: int) -> frozenset[str]:
    return frozenset(f"F{i}" for i in range(1, n + 1))


def _order(alias: str) -> tuple[int, str]:
    digits = alias[1:]
    return (int(digits), alias) if digits.isdigit() else (10**9, alias)


def check_aliases(out: AnalysisLlmOutput, n: int) -> list[str]:
    """Every alias the model used (conclusions, contradictions, edges) that is outside
    ``F1…Fn``, deduplicated and in numeric order. Non-empty fails the whole task."""
    used = {a for c in out.conclusions for a in c.supporting_findings}
    used |= {a for c in out.contradictions for a in c.findings}
    used |= {a for e in out.proposed_edges for a in (e.source, e.target)}
    return sorted(used - _valid(n), key=_order)


def clean_edges(edges: Sequence[AliasEdge], n: int) -> tuple[list[AliasEdge], list[str]]:
    """Drop self-edges, unknown types, endpoints outside ``F1…Fn`` and duplicates (first one
    wins), then cap at :data:`EDGE_CAP`. Returns the kept edges in order and one warning per
    dropped edge (one in total for the cap)."""
    valid = _valid(n)
    allowed = {t.value for t in EdgeType}
    kept: list[AliasEdge] = []
    seen: set[tuple[str, str, str]] = set()
    warnings: list[str] = []
    for i, e in enumerate(edges, start=1):
        key = (e.type, e.source, e.target)
        if e.type not in allowed:
            reason = "unknown type"
        elif e.source == e.target:
            reason = "self-edge"
        elif e.source not in valid or e.target not in valid:
            reason = f"endpoint outside F1..F{n}"
        elif key in seen:
            reason = "duplicate"
        else:
            seen.add(key)
            kept.append(e)
            continue
        warnings.append(f"proposed edge {i} dropped: {reason}")
    if len(kept) > EDGE_CAP:
        warnings.append(
            f"{len(kept) - EDGE_CAP} proposed edge(s) over the cap of {EDGE_CAP} dropped"
        )
        kept = kept[:EDGE_CAP]
    return kept, warnings


def gap_lines(missing: Sequence[AgentId]) -> list[str]:
    """One fixed, deterministic line per missing source, in the given order (FR-307)."""
    return [GAP_LINE.format(name=AGENT_DISPLAY_NAMES[AgentId(a)]) for a in missing]
