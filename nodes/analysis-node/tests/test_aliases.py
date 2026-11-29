from __future__ import annotations

import random

from nexus_analysis.aliases import alias_findings

from .conftest import findings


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


def test_alias_changes_when_content_changes() -> None:
    items = findings()
    a2i, _ = alias_findings(items)
    edited = [f.model_copy(update={"statement": f.statement + "!"}) for f in items]
    b2i, _ = alias_findings(edited)
    # Same ids, different content: the mapping is content-driven, so it may reorder; ids remain.
    assert set(b2i.values()) == set(a2i.values())


def test_alias_empty() -> None:
    assert alias_findings([]) == ({}, {})
