"""S5 demo pacing overlay: `make demo` runs the three agents in paced replay (no docker needed).

Static checks on infrastructure/docker/compose.demo.yaml. They prove the configuration only."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "infrastructure/docker/compose.demo.yaml"
AGENTS = ("sigint-agent", "geoint-agent", "analysis-agent")


def _demo_services() -> dict:
    return yaml.safe_load(DEMO.read_text())["services"]


def test_demo_overlay_paces_all_three_agents() -> None:
    services = _demo_services()
    for name in AGENTS:
        env = services[name]["environment"]
        assert env["NEXUS_LLM_MODE"] == "replay", name
        assert env["NEXUS_REPLAY_LATENCY_MS"] == "4000", name


def test_demo_overlay_touches_only_agents() -> None:
    services = _demo_services()
    assert sorted(services) == sorted(AGENTS)
    for name, svc in services.items():
        assert set(svc) == {"environment"}, name
