"""Audit summary read (S5 FR-530..532, S4a NFR-202).

A counts-only view of the audit events recorded against one investigation, for the operator's
story card: it proves an above-clearance read was filtered without naming any record. Rows are
grouped by caller, operation and outcome; no finding id, task id or actor appears.

- ``AuditReadGroup.count``: audit events in the group.
- ``AuditReadGroup.filtered_above_clearance_total``: sum of the hidden-by-clearance counts those
  events recorded (non-zero only on ``FILTERED`` read events).
- ``AuditSummary.denied_total``: events in the ``DENIED`` groups (authorization denials).
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from nexus_contracts.common import InvestigationId, ValueModel


class AuditReadGroup(ValueModel):
    caller: str
    operation: str
    outcome: Literal["SUCCESS", "FILTERED", "DENIED"]
    count: int = Field(ge=0)
    filtered_above_clearance_total: int = Field(ge=0)


class AuditSummary(ValueModel):
    investigation_id: InvestigationId
    reads: list[AuditReadGroup]
    denied_total: int = Field(ge=0)
