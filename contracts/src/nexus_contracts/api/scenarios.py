"""Scenario catalogue read model: ``GET /api/v1/scenarios`` (S5 FR-560).

``ScenarioSummary`` is the oracle-free projection the frontend needs to render a scenario: its
objective, the template's agents (so a WAITING chip can show before a task row exists), the
guided-demo ``Story`` and the manifest's entities for display names.
"""

from __future__ import annotations

from pydantic import Field

from nexus_contracts.common import AgentId, EntityType, ManifestId, ValueModel
from nexus_contracts.scenario.story import Story


class ScenarioEntity(ValueModel):
    id: ManifestId
    type: EntityType
    display_name: str = Field(min_length=1)
    used_by: str | None = None


class ScenarioSummary(ValueModel):
    id: ManifestId
    version: str
    objective: str
    task_count: int = Field(ge=0)
    agents: list[AgentId] = Field(description="Template task agents, in template order.")
    story: Story | None = None
    entities: list[ScenarioEntity]


class ScenarioList(ValueModel):
    items: list[ScenarioSummary]
