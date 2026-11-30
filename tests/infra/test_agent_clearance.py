"""An agent spec's clearance (agent card) must equal the Context Service policy write clearance;
for the read-only analysis agent, its read clearance (S4b FR-301)."""

import pytest

from nexus_analysis.spec import ANALYSIS
from nexus_context_service.policy import Policy
from nexus_geoint.spec import GEOINT
from nexus_sigint.spec import SIGINT


@pytest.mark.parametrize("spec", [SIGINT, GEOINT], ids=lambda s: s.agent_id.value)
def test_spec_clearance_matches_context_service_table(spec) -> None:
    assert spec.clearance == Policy.load(None).write_clearance(spec.agent_id.value)


def test_analysis_clearance_is_its_read_clearance() -> None:
    policy = Policy.load(None)
    assert policy.write_clearance(ANALYSIS.agent_id.value) is None
    assert ANALYSIS.clearance == policy.callers[ANALYSIS.agent_id.value].read
