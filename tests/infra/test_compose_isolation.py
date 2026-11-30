"""AC5 compose lint: findings persist only through the Context Service (spec §17.3 AC5, §14.2).

Static checks on infrastructure/docker/compose.yaml. They prove the *configuration*, not runtime
isolation: Compose networks on one host simulate segmentation (spec §14.2)."""

import json
from pathlib import Path

import pytest
import yaml

COMPOSE = Path(__file__).resolve().parents[2] / "infrastructure/docker/compose.yaml"
STORE_VOLUME = "relate-store"


@pytest.fixture(scope="module")
def services() -> dict:
    return yaml.safe_load(COMPOSE.read_text())["services"]


def _volume_sources(svc: dict) -> list[str]:
    out = []
    for v in svc.get("volumes", []):
        out.append(v.split(":", 1)[0] if isinstance(v, str) else v.get("source", ""))
    return out


def test_only_context_service_mounts_the_store(services: dict) -> None:
    mounting = sorted(n for n, s in services.items() if STORE_VOLUME in _volume_sources(s))
    assert mounting == ["context-service"]


def test_no_service_bind_mounts_a_store_path(services: dict) -> None:
    for name, svc in services.items():
        if name == "context-service":
            continue
        for src in _volume_sources(svc):
            assert "relate" not in src.lower(), (name, src)


def test_context_service_has_no_egress_network(services: dict) -> None:
    assert services["context-service"]["networks"] == ["nexus-context"]


def test_frontend_cannot_reach_context_or_agents(services: dict) -> None:
    assert services["frontend"]["networks"] == ["nexus-app"]


def test_agent_volume_sources_are_an_exact_allowlist(services: dict) -> None:
    """Every ``*-agent`` mounts exactly: its state volume, the oracle-free agent manifests, its own
    fixtures and its own replay recordings. Anything broader (e.g. ``../../data``) fails. The
    analysis agent has no fixtures (it reads findings through the Context Service, S4b)."""
    agents = [n for n in services if n.endswith("-agent")]
    assert agents, "no *-agent services found"
    for name in agents:
        short = name.removesuffix("-agent")
        allowed = {
            f"{short}-state",
            "../../data/agent-manifests",
            f"../../data/fixtures/{short}",
            f"../../data/replay/{name}",
        }
        if name == "analysis-agent":
            allowed.remove("../../data/fixtures/analysis")
        sources = [s.rstrip("/") for s in _volume_sources(services[name])]
        assert sorted(sources) == sorted(allowed), (name, sources)


def test_agents_do_not_mount_the_oracle_bearing_scenarios(services: dict) -> None:
    """Only the orchestrator mounts ``data/scenarios`` (full manifests, oracle included); the
    agents get the generated oracle-free projection instead."""
    agents = [n for n in services if n.endswith("-agent")]
    assert agents
    for name in agents:
        sources = [s.rstrip("/") for s in _volume_sources(services[name])]
        assert "../../data/scenarios" not in sources, name
        assert "../../data/agent-manifests" in sources, name


def test_read_only_data_mounts(services: dict) -> None:
    for name, svc in services.items():
        for v in svc.get("volumes", []):
            if isinstance(v, str) and "/data/" in v.split(":", 1)[0] and v.startswith("../"):
                assert v.endswith(":ro"), (name, v)


def test_geoint_networks_are_context_and_egress(services: dict) -> None:
    assert sorted(services["geoint-agent"]["networks"]) == ["nexus-context", "nexus-egress"]


def test_analysis_networks_are_context_and_egress(services: dict) -> None:
    svc = services["analysis-agent"]
    assert sorted(svc["networks"]) == ["nexus-context", "nexus-egress"]
    assert svc["build"]["args"]["PACKAGE"] == "nexus-analysis"
    env = svc["environment"]
    assert env["OPENAI_MODEL_ANALYSIS"] == "${OPENAI_MODEL_ANALYSIS:-gpt-5.4-2026-03-05}"
    assert "OPENAI_MODEL_EXTRACT" not in env


def test_orchestrator_enables_specialists_and_analysis(services: dict) -> None:
    """Both specialists and, from S4b, the analysis agent; the grant secret signs its task grant
    and must be the same value the Context Service verifies with (FR-350, FR-352)."""
    orch = services["orchestrator"]
    env = orch["environment"]
    assert env["NEXUS_ENABLED_AGENTS"] == "sigint-agent,geoint-agent,analysis-agent"
    assert json.loads(env["NEXUS_AGENT_URLS"]) == {
        "sigint-agent": "http://sigint-agent:8000",
        "geoint-agent": "http://geoint-agent:8000",
        "analysis-agent": "http://analysis-agent:8000",
    }
    for agent in ("sigint-agent", "geoint-agent", "analysis-agent"):
        assert orch["depends_on"][agent] == {"condition": "service_healthy"}
    ctx = services["context-service"]["environment"]
    assert env["NEXUS_TASK_GRANT_SECRET"] == ctx["NEXUS_TASK_GRANT_SECRET"]
    assert ctx["NEXUS_TOKEN_ANALYSIS_AGENT"] == "${NEXUS_TOKEN_ANALYSIS_AGENT:?run make secrets}"


def test_chaos_override_only_sets_environment() -> None:
    """compose.chaos.yaml must not add mounts, networks or ports (AC5 holds with it layered on)."""
    chaos = yaml.safe_load((COMPOSE.parent / "compose.chaos.yaml").read_text())
    assert set(chaos) == {"services"}
    for name, svc in chaos["services"].items():
        assert set(svc) == {"environment"}, name
    agents = [s for n, s in chaos["services"].items() if n.endswith("-agent")]
    assert agents and all(s["environment"]["NEXUS_LLM_MODE"] == "replay" for s in agents)


def test_chaos_override_never_dispatches_analysis_live() -> None:
    """`make chaos` covers the S3 ACs and must never reach a paid LLM (S4b final review C1).

    Two guards, both required: the orchestrator does not enable the analysis agent (so the
    PARTIAL(agent_not_enabled) / PARTIAL(deadline_exceeded) endings chaos.sh asserts still hold),
    and the analysis agent is pinned to replay in case it is ever dispatched anyway. Every
    ``*-agent`` service in compose.yaml must appear in the override pinned to replay, so a new
    agent cannot inherit ``NEXUS_LLM_MODE: live`` silently."""
    chaos = yaml.safe_load((COMPOSE.parent / "compose.chaos.yaml").read_text())["services"]
    enabled = chaos["orchestrator"]["environment"]["NEXUS_ENABLED_AGENTS"].split(",")
    assert enabled == ["sigint-agent", "geoint-agent"]
    base = yaml.safe_load(COMPOSE.read_text())["services"]
    for name in (n for n in base if n.endswith("-agent")):
        assert chaos.get(name, {}).get("environment", {}).get("NEXUS_LLM_MODE") == "replay", name


def test_chaos_script_refuses_a_live_analysis_agent() -> None:
    """chaos.sh checks, before any scenario, that analysis-agent runs in replay and that the
    orchestrator's enabled agents exclude analysis-agent (S4b final review C1)."""
    script = (COMPOSE.parents[2] / "scripts/chaos.sh").read_text()
    assert "exec -T analysis-agent printenv NEXUS_LLM_MODE" in script
    assert "exec -T orchestrator printenv NEXUS_ENABLED_AGENTS" in script
