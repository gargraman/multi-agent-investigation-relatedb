"""``scripts/e2e_replay.py`` cancels the investigation it created when it gives up on it (timeout,
error, Ctrl-C), so a run it no longer watches does not keep the agents (or, in live mode, the
model) busy. The stack is replaced by an ``httpx.MockTransport``. Also its S4b expectations
(FR-353): ``COMPLETED`` with all three agents in replay, and the assessment checks."""

from __future__ import annotations

import contextlib
import importlib.util
import sys
from pathlib import Path

import httpx
import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "e2e_replay.py"
INV = "inv_01TEST"


@pytest.fixture(scope="module")
def e2e():
    spec = importlib.util.spec_from_file_location("e2e_replay_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _investigation(status: str) -> dict:
    return {
        "id": INV,
        "scenario_id": "baseline-corroboration",
        "objective": "x",
        "status": status,
        "status_reason": None,
        "created_at": "2026-11-27T00:00:00Z",
        "updated_at": "2026-11-27T00:00:00Z",
        "deadline": "2026-11-27T00:10:00Z",
        "tokens_used": 0,
        "token_budget": 60000,
        "tasks": [],
    }


class Stack:
    def __init__(self, poll: httpx.Response | Exception, cancel_status: int = 200) -> None:
        self.poll = poll
        self.cancel_status = cancel_status
        self.calls: list[tuple[str, str]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.method, request.url.path))
        if request.method == "POST" and request.url.path == "/api/v1/investigations":
            return httpx.Response(201, json={"id": INV})
        if request.method == "POST" and request.url.path.endswith("/cancel"):
            return httpx.Response(self.cancel_status, json={"id": INV, "status": "CANCELLED"})
        if request.method == "GET" and request.url.path == f"/api/v1/investigations/{INV}":
            if isinstance(self.poll, Exception):
                raise self.poll
            return self.poll
        return httpx.Response(404, json={})

    def client(self) -> httpx.Client:
        return httpx.Client(
            base_url="http://stack.test", transport=httpx.MockTransport(self.handler)
        )

    def cancels(self) -> list[tuple[str, str]]:
        return [c for c in self.calls if c[1].endswith("/cancel")]


def test_timeout_cancels_the_investigation(e2e, monkeypatch) -> None:
    monkeypatch.setattr(e2e.time, "sleep", lambda s: None)
    stack = Stack(httpx.Response(200, json=_investigation("RUNNING")))
    with stack.client() as client:
        violations = e2e.run_scenario(client, "baseline-corroboration", timeout_s=0.0)
    assert violations and "not terminal" in violations[0]
    assert stack.cancels() == [("POST", f"/api/v1/investigations/{INV}/cancel")]


def test_error_while_polling_cancels_and_reraises(e2e) -> None:
    stack = Stack(httpx.ReadTimeout("boom"))
    with stack.client() as client, pytest.raises(httpx.ReadTimeout):
        e2e.run_scenario(client, "baseline-corroboration", timeout_s=60.0)
    assert stack.cancels() == [("POST", f"/api/v1/investigations/{INV}/cancel")]


def test_ctrl_c_while_polling_cancels_and_reraises(e2e, monkeypatch) -> None:
    def interrupted(_: float) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(e2e.time, "sleep", interrupted)  # Ctrl-C lands in the poll sleep
    stack = Stack(httpx.Response(200, json=_investigation("RUNNING")))
    with stack.client() as client, pytest.raises(KeyboardInterrupt):
        e2e.run_scenario(client, "baseline-corroboration", timeout_s=60.0)
    assert stack.cancels() == [("POST", f"/api/v1/investigations/{INV}/cancel")]


def test_cancel_refused_or_gone_is_ignored(e2e, monkeypatch) -> None:
    monkeypatch.setattr(e2e.time, "sleep", lambda s: None)
    stack = Stack(httpx.Response(200, json=_investigation("RUNNING")), cancel_status=409)
    with stack.client() as client:
        violations = e2e.run_scenario(client, "baseline-corroboration", timeout_s=0.0)
    assert len(violations) == 1 and len(stack.cancels()) == 1


def test_terminal_run_is_not_cancelled(e2e) -> None:
    stack = Stack(httpx.Response(200, json=_investigation("FAILED")))
    # the checks after the poll hit the double's 404s; only the cancel matters here
    errors = (httpx.HTTPError, ValueError, KeyError, TypeError, RuntimeError)
    with stack.client() as client, contextlib.suppress(*errors):
        e2e.run_scenario(client, "baseline-corroboration", timeout_s=60.0)
    assert stack.cancels() == []


# -- S4b FR-353: three agents, COMPLETED, an assessment ------------------------------------------


def _task(agent: str, status: str = "COMPLETED", mode: str = "replay") -> dict:
    return {
        "id": f"tsk_{agent.split('-')[0]}",
        "agent_id": agent,
        "task_type": {"sigint-agent": "analyze_comms", "geoint-agent": "analyze_movement"}.get(
            agent, "assess_findings"
        ),
        "status": status,
        "attempt": 1,
        "deadline": "2026-11-27T00:10:00Z",
        "usage": {"input_tokens": 1, "output_tokens": 1, "llm_calls": 1, "replayed": True},
        "llm_mode": mode,
        "created_at": "2026-11-27T00:00:00Z",
        "updated_at": "2026-11-27T00:00:00Z",
    }


AGENTS = ("sigint-agent", "geoint-agent", "analysis-agent")


def _inv(e2e, status: str = "COMPLETED", reason: str | None = None, tasks=None):
    body = _investigation(status) | {"status_reason": reason}
    body["tasks"] = [_task(a) for a in AGENTS] if tasks is None else tasks
    return e2e.Investigation.model_validate(body)


def test_expects_completed_with_all_three_agents(e2e) -> None:
    assert e2e.SCENARIOS == [
        "baseline-corroboration",
        "contradiction",
        "over-classified",
        "prompt-injection",
        "retraction",
    ]
    assert e2e.check_terminal(_inv(e2e)) == []


def test_partial_agent_not_enabled_now_fails(e2e) -> None:
    tasks = [_task("sigint-agent"), _task("geoint-agent")]
    violations = e2e.check_terminal(_inv(e2e, "PARTIAL", "agent_not_enabled", tasks))
    assert violations == [
        "status PARTIAL(agent_not_enabled), expected COMPLETED",
        "no analysis-agent task",
    ]


def test_live_analysis_task_fails(e2e) -> None:
    tasks = [_task("sigint-agent"), _task("geoint-agent"), _task("analysis-agent", mode="live")]
    [violation] = e2e.check_terminal(_inv(e2e, tasks=tasks))
    assert violation.startswith("analysis-agent task COMPLETED llm_mode=live")


def _assessment(e2e, statement: str, cited: list[str]):
    return e2e.Assessment.model_validate(
        {
            "assessment_id": "asm_01TEST",
            "investigation_id": INV,
            "status": "ACTIVE",
            "max_classification_cited": "DEMO-LOW",
            "summary": "s",
            "conclusions": [
                {
                    "statement": statement,
                    "kind": "INFERENCE",
                    "confidence": 0.5,
                    "confidence_band": "MODERATE",
                    "supporting_finding_ids": cited,
                }
            ],
            "model_id": "m",
            "prompt_version": "analysis-assess@1.0.0",
        }
    )


def _oracle(e2e, scenario: str):
    return e2e.load_manifest(e2e.REPO_ROOT / "data" / "scenarios" / scenario).oracle


def test_assessment_checks(e2e) -> None:
    fid = "fnd_01TEST"
    ok = _assessment(e2e, "DELTA and ECHO are connected.", [fid])
    assert e2e.check_assessment(_oracle(e2e, "baseline-corroboration"), ok, {fid}) == []

    unknown = _assessment(e2e, "x", ["fnd_02OTHER"])
    assert e2e.check_assessment(_oracle(e2e, "baseline-corroboration"), unknown, {fid}) == [
        "assessment cites unknown finding fnd_02OTHER"
    ]
    # analysis-only forbidden strings (over-classified), never pack level
    leak = _assessment(e2e, "kestrel-alt spoke to BRAVO.", [fid])
    assert e2e.check_assessment(_oracle(e2e, "over-classified"), leak, {fid}) == [
        "assessment contains analysis-forbidden string 'kestrel-alt'"
    ]
