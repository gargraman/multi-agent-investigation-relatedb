"""Guided-demo story block of a scenario manifest (S5 FR-501..507).

A ``Story`` is operator-facing metadata: a headline, a beat, and up to six checklist steps. Each
step is completed by exactly one ``done_when`` rule that the frontend evaluates against the
investigation's own read models. The story is part of ``ScenarioManifest`` only; it never reaches
agents (``AgentManifest`` has no ``story`` field).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from nexus_contracts.common import AgentId, Classification, FindingStatus, ValueModel

if TYPE_CHECKING:  # manifest.py imports this module
    from nexus_contracts.scenario.manifest import ScenarioManifest

ShowMeTarget = Literal[
    "hidden_link",
    "contradictions",
    "evidence",
    "assessment",
    "provenance",
    "graph",
    "findings",
]

StepId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]*$", max_length=64)]


class FindingRule(ValueModel):
    """A finding about every listed entity exists (optionally by agent and status)."""

    source_agent: AgentId | None = None
    about_all: list[str] = Field(min_length=1)
    status: FindingStatus | None = None


class AssessmentRule(ValueModel):
    """An assessment has been produced."""


class ProvenanceRule(ValueModel):
    """The provenance view of the assessment has been resolved."""


class ContradictionRule(ValueModel):
    """A contradiction pair involving ``entity`` exists."""

    entity: str


class HiddenLinkRule(ValueModel):
    """A hidden link ``a`` -- ``via`` -- ``b`` is present (or, with ``absent``, is not)."""

    a: str
    via: str
    b: str
    absent: bool = False


class RetractedRule(ValueModel):
    """Evidence ``evidence_id`` has been retracted."""

    evidence_id: str


class AuditRule(ValueModel):
    """The audit log records at least ``filtered_min`` clearance-filtered reads."""

    filtered_min: int = Field(ge=1)


class ClassificationCitedMaxRule(ValueModel):
    """The assessment cites nothing above classification ``level``."""

    level: Classification


class AssessmentExcludesRule(ValueModel):
    """The assessment text contains none of ``strings``."""

    strings: list[str] = Field(min_length=1)


_RULE_KEYS = (
    "finding",
    "assessment",
    "provenance",
    "contradiction",
    "hidden_link",
    "retracted",
    "audit",
    "classification_cited_max",
    "assessment_excludes",
)


class DoneWhen(ValueModel):
    """Exactly one completion rule per step."""

    finding: FindingRule | None = None
    assessment: AssessmentRule | None = None
    provenance: ProvenanceRule | None = None
    contradiction: ContradictionRule | None = None
    hidden_link: HiddenLinkRule | None = None
    retracted: RetractedRule | None = None
    audit: AuditRule | None = None
    classification_cited_max: ClassificationCitedMaxRule | None = None
    assessment_excludes: AssessmentExcludesRule | None = None

    @model_validator(mode="after")
    def _exactly_one_rule(self) -> DoneWhen:
        set_keys = [k for k in _RULE_KEYS if getattr(self, k) is not None]
        if len(set_keys) != 1:
            raise ValueError(f"done_when needs exactly one rule, got {set_keys or 'none'}")
        return self

    def entity_refs(self) -> list[str]:
        """Manifest entity ids named by the rule."""
        if self.finding is not None:
            return list(self.finding.about_all)
        if self.contradiction is not None:
            return [self.contradiction.entity]
        if self.hidden_link is not None:
            h = self.hidden_link
            return [h.a, h.via, h.b]
        return []

    def evidence_refs(self) -> list[str]:
        """Manifest evidence ids named by the rule."""
        return [self.retracted.evidence_id] if self.retracted is not None else []


class StoryStep(ValueModel):
    id: StepId
    label: str = Field(min_length=1, max_length=80)
    done_when: DoneWhen
    show_me: ShowMeTarget | None = None
    evidence_id: str | None = None

    @model_validator(mode="after")
    def _evidence_id_needs_evidence_target(self) -> StoryStep:
        if self.evidence_id is not None and self.show_me != "evidence":
            raise ValueError(f"{self.id}: evidence_id is only valid with show_me='evidence'")
        return self


class Story(ValueModel):
    headline: str = Field(min_length=1, max_length=120)
    beat: str = Field(min_length=1, max_length=120)
    steps: list[StoryStep] = Field(min_length=1, max_length=6)

    @model_validator(mode="after")
    def _unique_step_ids(self) -> Story:
        ids = [s.id for s in self.steps]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise ValueError(f"duplicate step id: {dupes}")
        return self


def people_of(manifest: ScenarioManifest, ids: Iterable[str]) -> set[str]:
    """Resolve handle ids to the person who uses them (FR-502a); other ids are kept as-is."""
    used_by = {e.id: e.used_by for e in manifest.entities if e.used_by is not None}
    return {used_by.get(i, i) for i in ids}
