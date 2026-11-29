"""Agent-internal LLM output model for Analysis (S4b FR-308). Not a wire contract.

``AnalysisLlmOutput`` is the ``_AssessmentBody`` fields minus ``model_id``/``prompt_version``, in
alias form (every finding reference is ``F<n>``), plus ``proposed_edges``.

Strict-schema compatible like the specialists' schemas: every field required, no extra fields, no
reliance on ``minimum``/``maxLength``/``pattern`` keywords (the generated JSON schema carries
plain types and enums only). The rules the schema does not carry are pydantic validators, so a
violation fails parsing and triggers the single repair call:

- every finding reference matches ``^F\\d+$`` (a raw ``fnd_`` id never parses);
- confidence in [0, 1]; text non-empty and at most 2000 characters (``ShortText``);
- at least one conclusion, each citing at least one alias, with no alias repeated;
- a contradiction names exactly two distinct aliases.

Whether an alias is in ``F1…Fn`` and whether an edge is well-formed are local checks after
parsing (:mod:`nexus_analysis.checks`): an unknown alias fails the task, a bad edge is dropped.
The edge ``type`` is a plain string for that reason.
"""

from __future__ import annotations

import math
import re
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, model_validator

from nexus_contracts.common import ConfidenceBand, FindingKind

SCHEMA_VERSION = "analysis-llm-output@1.0.0"
TEXT_MAX = 2000  # ShortText

_ALIAS_RE = re.compile(r"^F\d+$")

__all__ = [
    "SCHEMA_VERSION",
    "AliasConclusion",
    "AliasContradiction",
    "AliasEdge",
    "AnalysisLlmOutput",
]


def _alias(value: str) -> str:
    if not _ALIAS_RE.match(value):
        raise ValueError("must be a finding alias F<n>")
    return value


def _text(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be empty")
    if len(value) > TEXT_MAX:
        raise ValueError(f"must be at most {TEXT_MAX} characters")
    return value


def _confidence(value: float) -> float:
    if not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise ValueError("must be within [0, 1]")
    return value


Alias = Annotated[str, AfterValidator(_alias)]
Text = Annotated[str, AfterValidator(_text)]
Score = Annotated[float, AfterValidator(_confidence)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AliasConclusion(_Strict):
    statement: Text
    kind: FindingKind
    confidence: Score
    confidence_band: ConfidenceBand
    supporting_findings: list[Alias]
    limitations: list[Text]

    @model_validator(mode="after")
    def _cites(self) -> AliasConclusion:
        if not self.supporting_findings:
            raise ValueError("a conclusion must cite at least one finding alias")
        if len(set(self.supporting_findings)) != len(self.supporting_findings):
            raise ValueError("supporting_findings must not repeat an alias")
        return self


class AliasContradiction(_Strict):
    findings: list[Alias]
    description: Text
    effect_on_confidence: Text

    @model_validator(mode="after")
    def _pair(self) -> AliasContradiction:
        if len(self.findings) != 2 or self.findings[0] == self.findings[1]:
            raise ValueError("a contradiction names exactly two distinct finding aliases")
        return self


class AliasEdge(_Strict):
    """``(source)-[:type]->(target)`` in alias form; checked by ``clean_edges``."""

    type: str
    source: Alias
    target: Alias


class AnalysisLlmOutput(_Strict):
    summary: Text
    conclusions: list[AliasConclusion]
    contradictions: list[AliasContradiction]
    information_gaps: list[Text]
    follow_up_questions: list[Text]
    proposed_edges: list[AliasEdge]

    @model_validator(mode="after")
    def _has_conclusion(self) -> AnalysisLlmOutput:
        if not self.conclusions:
            raise ValueError("at least one conclusion is required")
        return self
