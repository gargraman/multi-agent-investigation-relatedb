"""Analysis agent configuration (S4b FR-309).

The fields, env vars and path semantics live in :mod:`nexus_shared.agent.settings`; this module
pins the Analysis identity (``service_name``, ``sqlite_path``) and its model. The model comes from
``OPENAI_MODEL_ANALYSIS`` (a pinned dated snapshot, never an alias); ``OPENAI_MODEL_EXTRACT``
stays the specialists' model and is ignored here. ``REPLAY_DIR`` holds ``analysis-agent/``.
"""

from __future__ import annotations

from pathlib import Path

from nexus_shared.agent.settings import ACCEPTED_CALLERS, AgentSettings, load_token_registry

__all__ = ["ACCEPTED_CALLERS", "ANALYSIS_MODEL", "AnalysisSettings", "load_token_registry"]

ANALYSIS_MODEL = "gpt-5.4-2026-03-05"


class AnalysisSettings(AgentSettings):
    service_name: str = "analysis-agent"
    sqlite_path: Path = Path("var/analysis.sqlite")
    openai_model_analysis: str = ANALYSIS_MODEL

    @property
    def llm_model(self) -> str:
        return self.openai_model_analysis
