"""``GET /api/v1/scenarios`` serves the guided-demo story, template agents and entities (S5)."""

from __future__ import annotations

from orch_testkit import SCENARIO, SCENARIOS_DIR, FakeContextService, running

from nexus_contracts.scenario.loader import load_manifest

MANIFEST = load_manifest(SCENARIOS_DIR / SCENARIO / "manifest.yaml")


async def _items(make_app) -> dict[str, dict]:
    app = make_app(FakeContextService())
    async with running(app) as client:
        body = (await client.get("/api/v1/scenarios")).json()
    return {s["id"]: s for s in body["items"]}


async def test_scenarios_include_story(make_app) -> None:
    item = (await _items(make_app))[SCENARIO]
    assert MANIFEST.story is not None
    assert item["story"]["headline"] == MANIFEST.story.headline
    assert len(item["story"]["steps"]) == len(MANIFEST.story.steps)


async def test_scenarios_include_entities_with_used_by(make_app) -> None:
    item = (await _items(make_app))[SCENARIO]
    by_id = {e["id"]: e for e in item["entities"]}
    assert set(by_id) == {e.id for e in MANIFEST.entities}
    assert by_id["HDL-ALPHA-1"]["used_by"] == "ENT-ALPHA"
    assert by_id["HDL-ALPHA-1"]["display_name"] == "kestrel-7"
    assert by_id["ENT-ALPHA"]["type"] == "PERSON"
    assert by_id["ENT-ALPHA"]["used_by"] is None


async def test_scenarios_agents_follow_template_order(make_app) -> None:
    item = (await _items(make_app))[SCENARIO]
    assert item["agents"] == [t.agent.value for t in MANIFEST.template.tasks]
    assert item["task_count"] == len(item["agents"])


async def test_every_scenario_ships_a_story(make_app) -> None:
    items = await _items(make_app)
    assert len(items) == 5
    assert all(item["story"] is not None for item in items.values())


async def test_scenarios_never_include_oracle(make_app) -> None:
    for item in (await _items(make_app)).values():
        assert "oracle" not in item
