from __future__ import annotations

import json
import random

from nexus_analysis.aliases import _digest, alias_findings
from nexus_analysis.inputs import build_input
from nexus_contracts.common import FindingStatus

from .conftest import context, findings, manifest


def _by_content(alias_to_id: dict[str, str], items) -> dict[str, str]:
    statements = {f.id: f.statement for f in items}
    return {alias: statements[fid] for alias, fid in alias_to_id.items()}


def test_alias_order_stable_under_id_and_order_shuffle() -> None:
    first = findings()
    a2i, i2a = alias_findings(first)
    assert sorted(a2i) == ["F1", "F2", "F3"]
    assert {v: k for k, v in a2i.items()} == i2a

    shuffled = findings(prefix="fnd_new")
    random.Random(7).shuffle(shuffled)
    shuffled.reverse()
    b2i, _ = alias_findings(shuffled)
    assert set(b2i.values()) == {f.id for f in shuffled}  # fresh ids
    assert _by_content(a2i, first) == _by_content(b2i, shuffled)


def test_alias_follows_content_change() -> None:
    """Editing the statement of the finding that holds F3 so its content digest sorts first moves
    it to F1, and the other two shift down in their original order."""
    items = findings()
    a2i, i2a = alias_findings(items)
    last = a2i["F3"]
    others = [a2i["F1"], a2i["F2"]]
    lowest = min(_digest(f) for f in items)
    target = next(f for f in items if f.id == last)
    for n in range(10_000):  # deterministic search for a statement whose digest sorts first
        edited_target = target.model_copy(update={"statement": f"{target.statement} v{n}"})
        if _digest(edited_target) < lowest:
            break
    else:  # pragma: no cover
        raise AssertionError("no reordering statement found")
    edited = [edited_target if f.id == last else f for f in items]
    b2i, _ = alias_findings(edited)
    assert b2i == {"F1": last, "F2": others[0], "F3": others[1]}
    assert i2a[last] == "F3"


def test_alias_tie_break_on_status_is_stable_under_fresh_ids() -> None:
    """Two findings with identical hashed content that differ only in status: the prompt input
    must be byte-identical whatever their ids (NFR-302)."""
    base = findings()[1]

    def pair(active_id: str, disputed_id: str):
        return [
            base.model_copy(update={"id": active_id, "status": FindingStatus.ACTIVE}),
            base.model_copy(update={"id": disputed_id, "status": FindingStatus.DISPUTED}),
        ]

    def prompt_bytes(items) -> str:
        ctx = context(items)
        a2i, _ = alias_findings(ctx.findings)
        return json.dumps(build_input(ctx, a2i, [], "x", manifest=manifest()), sort_keys=True)

    first = prompt_bytes(pair("fnd_a", "fnd_b"))
    fresh = prompt_bytes(list(reversed(pair("fnd_z", "fnd_y"))))  # id order flipped
    assert first == fresh
    statuses = [f["status"] for f in json.loads(first)["findings"]]
    assert statuses == ["ACTIVE", "DISPUTED"]


def test_alias_empty() -> None:
    assert alias_findings([]) == ({}, {})
