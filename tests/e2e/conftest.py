"""E2E wiring: puts ``scripts/`` on ``sys.path`` so tests import ``inproc_stack`` (the in-process
full-stack harness) by name."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
