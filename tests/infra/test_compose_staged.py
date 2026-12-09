"""S5 staged-UI overlay: Story-b of `make e2e-ui-staged` (45 s task deadline, agents in replay).

Static checks on infrastructure/docker/compose.staged.yaml. They prove the configuration only."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
STAGED = ROOT / "infrastructure/docker/compose.staged.yaml"
AGENTS = ("sigint-agent", "geoint-agent", "analysis-agent")


def _services() -> dict:
    return yaml.safe_load(STAGED.read_text())["services"]


def test_staged_overlay_shortens_the_task_deadline_and_keeps_all_agents() -> None:
    orch = _services()["orchestrator"]["environment"]
    assert orch["NEXUS_TASK_DEADLINE_SECONDS"] == "45"
    assert "NEXUS_ENABLED_AGENTS" not in orch  # inherits all three from compose.yaml


def test_staged_overlay_pins_agents_to_unpaced_replay() -> None:
    services = _services()
    for name in AGENTS:
        env = services[name]["environment"]
        assert env["NEXUS_LLM_MODE"] == "replay", name
        assert "NEXUS_REPLAY_LATENCY_MS" not in env, name


def test_staged_overlay_only_sets_environment() -> None:
    services = _services()
    assert sorted(services) == sorted(("orchestrator", *AGENTS))
    for name, svc in services.items():
        assert set(svc) == {"environment"}, name
