"""S5 Playwright make targets: where s3-cancel (FR-150) runs.

Reads `make -n` (a dry run: prints the recipe, executes nothing, starts no container). Proves the
wiring only, not that the specs pass."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(shutil.which("make") is None, reason="make not installed")


def _dry_run(target: str) -> str:
    # `.env` is a prerequisite of both targets; -W treats it as present so the dry run never builds it.
    out = subprocess.run(
        ["make", "-n", "-W", ".env", target], cwd=ROOT, capture_output=True, text=True, check=True
    )
    return out.stdout


def test_e2e_ui_leaves_s3_cancel_out() -> None:
    assert "--grep-invert FR-150" in _dry_run("e2e-ui")


def test_e2e_ui_staged_runs_s3_cancel_on_demo_paced_agents_before_story_b() -> None:
    recipe = _dry_run("e2e-ui-staged")
    demo_up = recipe.index("compose.demo.yaml")
    cancel = recipe.index("--project chromium -g FR-150")
    staged_up = recipe.index("compose.staged.yaml --env-file .env up")
    assert demo_up < cancel < staged_up
    # The trap restores the services it recreated, and nothing touches volumes.
    assert "trap restore EXIT" in recipe
    assert "down" not in recipe.split()
    assert "-v" not in recipe.split() and "--volumes" not in recipe
