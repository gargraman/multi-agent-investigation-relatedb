"""scripts/verify_openai.py post-parse check path, on canned outputs (no network, no key)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

from nexus_sigint.schemas import SigintLlmOutput

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load() -> ModuleType:
    script = REPO_ROOT / "scripts" / "verify_openai.py"
    spec = importlib.util.spec_from_file_location("verify_openai", script)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["verify_openai"] = mod
    spec.loader.exec_module(mod)
    return mod


vo = _load()


def _output(statement: str, reasoning: str = "Three records on distinct days.") -> SigintLlmOutput:
    item: dict[str, Any] = {
        "candidate_id": "C1",
        "pattern_label": "RECURRING_CONTACT",
        "confidence": 0.8,
        "statement": statement,
        "reasoning_summary": reasoning,
    }
    return SigintLlmOutput.model_validate({"classifications": [item]})


def test_probe_output_citing_its_own_handles_and_evidence_passes() -> None:
    out = _output("HDL-ALPHA-1 and HDL-CHARLIE-1 in repeated contact.", "Per ev-probe-1.")
    assert vo.probe_violations(out) == []


def test_probe_output_citing_a_foreign_handle_fails() -> None:
    assert vo.probe_violations(_output("HDL-ALPHA-1 linked to HDL-BRAVO-1.")) == [
        "C1.statement references an id outside its candidate"
    ]


def _analysis_output(*aliases: str):
    from nexus_analysis.schemas import AnalysisLlmOutput

    return AnalysisLlmOutput.model_validate(
        {
            "summary": "s",
            "conclusions": [
                {
                    "statement": "c",
                    "kind": "INFERENCE",
                    "confidence": 0.4,
                    "confidence_band": "LOW",
                    "supporting_findings": list(aliases),
                    "limitations": [],
                }
            ],
            "contradictions": [],
            "information_gaps": [],
            "follow_up_questions": [],
            "proposed_edges": [],
        }
    )


def test_analysis_probe_input_is_aliased_and_id_free() -> None:
    import json

    text = json.dumps(vo.ANALYSIS_PROBE_INPUT)
    assert [f["alias"] for f in vo.ANALYSIS_PROBE_INPUT["findings"]] == ["F1", "F2"]
    assert "fnd_" not in text and "grant" not in text


def test_analysis_probe_flags_unknown_alias() -> None:
    assert vo.analysis_probe_violations(_analysis_output("F1", "F2")) == []
    assert vo.analysis_probe_violations(_analysis_output("F1", "F3")) == [
        "unknown finding alias(es): F3"
    ]


class _FakeProvider:
    def __init__(self, model: str, closed: list[str]) -> None:
        self.model = model
        self.closed = closed

    async def aclose(self) -> None:
        self.closed.append(self.model)


def _run_probes(results: dict[str, Any], available: set[str]) -> tuple[int, list[str], list[str]]:
    """Run ``vo.run_probes`` with fake probes/providers; returns (rc, probes called, closed)."""
    import asyncio

    called: list[str] = []
    closed: list[str] = []

    def probe(name: str):
        async def run(provider: _FakeProvider) -> int:
            called.append(name)
            outcome = results[name]
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

        return run

    probes = [
        ("extract", "m-extract", probe("extract")),
        ("analysis", "m-analysis", probe("analysis")),
    ]
    rc = asyncio.run(vo.run_probes(probes, available, lambda model: _FakeProvider(model, closed)))
    return rc, called, closed


def test_failing_extract_probe_does_not_hide_the_analysis_probe(capsys: Any) -> None:
    rc, called, closed = _run_probes({"extract": 1, "analysis": 0}, {"m-extract", "m-analysis"})
    out = capsys.readouterr().out
    assert rc == 1 and called == ["extract", "analysis"] and closed == ["m-extract", "m-analysis"]
    assert "extract probe (m-extract): FAIL" in out and "analysis probe (m-analysis): PASS" in out
    assert "\nPASS\n" not in out


def test_failing_analysis_probe_does_not_hide_the_extract_probe(capsys: Any) -> None:
    rc, called, _ = _run_probes({"extract": 0, "analysis": 1}, {"m-extract", "m-analysis"})
    out = capsys.readouterr().out
    assert rc == 1 and called == ["extract", "analysis"]
    assert "extract probe (m-extract): PASS" in out and "analysis probe (m-analysis): FAIL" in out


def test_missing_model_or_crash_is_reported_and_the_other_probe_still_runs(capsys: Any) -> None:
    rc, called, _ = _run_probes({"extract": 0, "analysis": 0}, {"m-analysis"})
    out = capsys.readouterr().out
    assert rc == 1 and called == ["analysis"]
    assert "model m-extract not available" in out and "analysis probe (m-analysis): PASS" in out

    rc, called, closed = _run_probes(
        {"extract": RuntimeError("boom"), "analysis": 0}, {"m-extract", "m-analysis"}
    )
    out = capsys.readouterr().out
    assert rc == 1 and called == ["extract", "analysis"] and closed == ["m-extract", "m-analysis"]
    assert "extract probe (m-extract): FAIL" in out and "RuntimeError" in out


def test_all_probes_passing_returns_zero(capsys: Any) -> None:
    rc, called, _ = _run_probes({"extract": 0, "analysis": 0}, {"m-extract", "m-analysis"})
    assert rc == 0 and called == ["extract", "analysis"]
    assert capsys.readouterr().out.rstrip().endswith("PASS")
