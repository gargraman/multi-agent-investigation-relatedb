"""Read-model fields the S5 UI consumes (S5 FR-560): ``Assessment.max_classification_cited`` and
evidence ``owner_node_id`` / ``status`` on ``ContextEvidenceRef`` (same semantics as the
provenance trail's ``ProvenanceEvidence``)."""

import httpx

from nexus_contracts.api.context import InvestigationContext
from nexus_contracts.api.graph import Provenance
from nexus_contracts.common import Classification

from . import test_assessments as base
from .conftest import ORCH
from .test_assessments import INV, Seeded, assessment_body, post_assessment_ok, retrieve

# Fixture objects re-exported by assignment (not import-by-name) so pytest finds them here
# without ruff seeing a redefinition.
app = base.app
client = base.client
seeded = base.seeded

OPERATOR = {**ORCH, "X-Nexus-Actor": "operator:demo"}


async def context(client: httpx.AsyncClient) -> InvestigationContext:
    r = await client.get(f"/v1/investigations/{INV}/context", headers=ORCH)
    assert r.status_code == 200, r.text
    return InvestigationContext.model_validate(r.json())


async def test_assessment_max_classification_cited_is_max_of_cited(
    client: httpx.AsyncClient, seeded: Seeded
) -> None:
    # low is DEMO-LOW, f1 is DEMO-MID: the ceiling is the highest cited, not the lowest/default.
    await retrieve(client)
    resp = await post_assessment_ok(client, assessment_body([seeded.low, seeded.f1]))
    asm = (await context(client)).assessment
    assert asm is not None
    assert asm.max_classification_cited is Classification.DEMO_MID

    url = f"/v1/assessments/{resp['assessment_id']}/provenance"
    prov = Provenance.model_validate((await client.get(url, headers=ORCH)).json())
    cited = {f.finding_id: f.classification for f in prov.findings}
    assert cited == {seeded.low: Classification.DEMO_LOW, seeded.f1: Classification.DEMO_MID}
    assert asm.max_classification_cited == max(cited.values(), key=lambda c: c.rank)


async def test_assessment_ceiling_ignores_uncited_higher_findings(
    client: httpx.AsyncClient, seeded: Seeded
) -> None:
    # The investigation also holds a DEMO-HIGH finding (seeded.high) and DEMO-MID ones; citing only
    # the DEMO-LOW finding must not report a higher ceiling.
    await retrieve(client)
    await post_assessment_ok(client, assessment_body([seeded.low]))
    asm = (await context(client)).assessment
    assert asm is not None
    assert asm.max_classification_cited is Classification.DEMO_LOW


async def test_context_evidence_has_owner_and_status(
    client: httpx.AsyncClient, seeded: Seeded
) -> None:
    ctx = await context(client)
    refs = [e for f in ctx.findings for e in f.evidence]
    assert refs
    assert all(e.owner_node_id for e in refs)
    assert {e.status for e in refs} == {"ACTIVE"}
    owners = {e.evidence_id: e.owner_node_id for e in refs}
    assert owners["ev-sig-003"] == "sigint-agent"
    assert owners["ev-geo-001"] == "geoint-agent"

    rr = await client.post(
        f"/v1/investigations/{INV}/evidence/ev-sig-003/retract",
        json={"reason": "tampered"},
        headers=OPERATOR,
    )
    assert rr.status_code == 201, rr.text
    after = {e.evidence_id: e.status for f in (await context(client)).findings for e in f.evidence}
    assert after["ev-sig-003"] == "RETRACTED"
    assert after["ev-geo-001"] == "ACTIVE"
