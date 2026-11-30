"""``make secrets`` (scripts/gen_secrets.py) writes every bearer token and the task-grant secret
(S4b FR-350/FR-352). Runs against a temporary .env only; never the repo's real one."""

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/gen_secrets.py"


@pytest.fixture
def gen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    spec = importlib.util.spec_from_file_location("gen_secrets_under_test", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "ENV", tmp_path / ".env")

    def run(*argv: str) -> dict[str, str]:
        monkeypatch.setattr(sys, "argv", ["gen_secrets.py", *argv])
        assert mod.main() == 0
        lines = (tmp_path / ".env").read_text().splitlines()
        return dict(ln.split("=", 1) for ln in lines if "=" in ln)

    return run, tmp_path / ".env"


def test_writes_task_grant_secret(gen) -> None:
    run, _ = gen
    values = run()
    assert len(values["NEXUS_TASK_GRANT_SECRET"]) >= 32
    assert len(values["NEXUS_TOKEN_ANALYSIS_AGENT"]) >= 32


def test_keeps_existing_values_and_rotate_replaces(gen) -> None:
    run, env = gen
    env.write_text("OPENAI_API_KEY=placeholder\n")
    first = run()
    assert first["OPENAI_API_KEY"] == "placeholder"
    assert run() == first
    rotated = run("--rotate")
    assert rotated["OPENAI_API_KEY"] == "placeholder"
    assert rotated["NEXUS_TASK_GRANT_SECRET"] != first["NEXUS_TASK_GRANT_SECRET"]
