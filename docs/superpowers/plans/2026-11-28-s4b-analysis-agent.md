# S4b Analysis Agent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the Analysis agent and the orchestrator's `ANALYZING` step, so an investigation runs specialists → analysis → `COMPLETED`. Guard it with a signed task grant, and prove AC6/7/9/16/18 on five seeded scenarios in replay.

**Architecture:**
- The analysis node is a new `AgentSpec` on the shared runtime (S3a). It reads `/context` once through a runtime-supplied `ContextReader`, aliases findings `F1…Fn`, makes one structured LLM call (via the existing `classify_with_repair`), checks locally, and returns an `AssessmentSubmission` that the runtime submits.
- The orchestrator creates the analysis task only after the specialists finish (§8.4). It mints a stateless HMAC grant from the task's stored deadline, so a re-dispatch gets a fresh grant with no new storage.
- A new in-process stack harness (real orchestrator + 3 real agent apps + real Context Service on ASGI transports) carries the E2E tests and the analysis recorder.

**Tech Stack:** uv workspace, Python 3.12, FastAPI, httpx ASGI transports, Pydantic v2 contracts (`make schemas`), Relate embedded graph, OpenTelemetry, pytest.

**Spec:** `specs/02-features/S4b-analysis-agent.md` (approved 2026-11-28). Main spec: `specs/00-product/Nexus_MVP_Architecture_and_Design_Specification.md` v1.3. Builds on `specs/02-features/S4a-graph-governance.md`.

## Global Constraints

- Analysis model `OPENAI_MODEL_ANALYSIS=gpt-5.4-2026-03-05` (pinned snapshot, never an alias). Specialists keep `OPENAI_MODEL_EXTRACT`.
- Prompt id `analysis-assess@1.0.0`. Agent id `analysis-agent`. Task type `assess_findings`.
- Analysis task deadline 240 s: `min(now + 240 s, investigation deadline)`. Analysis budget = `cap − Σ reported usage`. If below `NEXUS_MIN_ANALYSIS_TOKENS` (default 8000), the investigation ends `RUNNING → PARTIAL(budget_exceeded)` and no analysis task is created.
- `AssessmentSubmission.proposed_edges` `max_length=50`.
- Aliases `F1…Fn` in ascending order of `sha256(canonical_json(content))`. Content = statement, kind, confidence, confidence_band, classification, source_agent_id, assertions, evidence refs. Never ids or timestamps.
- Gap line, exact: `"<agent display name> did not complete; its source is missing from this assessment."`. Gap lines come before any model-written gaps.
- Grant = `base64url(payload) + "." + base64url(HMAC-SHA256(secret, payload))`, where:
  - `payload = canonical_json({task_id, investigation_id, exp})`;
  - `exp = task deadline + 60 s`;
  - the secret comes from `NEXUS_TASK_GRANT_SECRET`, never logged.
- Grant failure (missing, tampered, expired, task mismatch) → 403 `forbidden` plus a DENIED audit. Grant for another investigation → 404 plus a DENIED audit.
- 404, never 403, for objects outside the caller's scope (S4a).
- Prompt input contains no raw evidence text, no DEMO-HIGH material and no grant.
- **No live OpenAI calls by any implementer, ever.** Tests run with `NEXUS_LLM_MODE=replay` or scripted providers. Live recording is Task 10, a user-approval gate run by the controller.
- No docker in implementer tasks. Never print or commit `.env` or keys.
- Commits: Conventional Commits, identity `gargraman <r.m.garg@gmail.com>`, trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never push.
- Each task ends green: `uv run --all-packages pytest -q`, `make lint`, `make schemas-check`.

## Review Focus

1. **Races and resume must never create a second analysis task.** Two specialists finishing in the same poll cycle, or a resume sweep after a crash between "specialists terminal" and "analysis row inserted", still give exactly one analysis task row. The pinning test is in Task 6.
2. **Cancel during ANALYZING.** The investigation ends CANCELLED and no assessment is written; the submit gets 409 `investigation_cancelled` and the task becomes CANCELED. The pinning test is in Task 8.
3. **A budget too small for the prompt itself.** The agent's `TokenBudget` refuses before any LLM call, the task fails `budget_exceeded`, and the investigation ends `PARTIAL(budget_exceeded)`. The pinning test is in Task 5 (agent) and Task 8 (E2E).
4. **A grant minted for task A, presented with task B's `X-Nexus-Task-Id`** (same investigation) gets 403. The pinning test is in Task 3.
5. **Analysis agent restarts mid-run.** The re-dispatch keeps the same `task_id`, gets attempt 2 with a fresh grant, and produces at most one assessment. The pinning test is in Task 6 (grant freshness) and Task 8 (E2E).

---

## File Structure

| Area | Files |
|---|---|
| Contracts | `contracts/src/nexus_contracts/api/assessments.py` (cap), `a2a/task.py` (`missing_sources`, `task_grant`), `api/errors.py` (`NO_FINDINGS`), `scenario/oracle.py` (`AnalysisExpectations`), `scenario/oracle_check.py` (`check_analysis`), `schemas/` (regenerated) |
| Shared | `shared/src/nexus_shared/task_grant.py` (new), `shared/src/nexus_shared/agent/spec.py`, `runner.py`, `context_client.py`, `app.py`, `settings.py` |
| Context Service | `scope.py`, `routes.py` (assessments), `settings.py`, `repository.py` (span move), `tests/conftest.py` |
| Analysis node | `nodes/analysis-node/src/nexus_analysis/{aliases,inputs,checks,schemas,pipeline,spec,settings,main}.py`, `prompts/analysis-assess@1.0.0.md`, `tests/` |
| SIGINT/GEOINT | `spec.py` only (accept and ignore the new `context` kwarg) |
| Orchestrator | `settings.py`, `workflow/creation.py`, `workflow/analysis.py` (new: advance to ANALYZING), `workflow/dispatch.py`, `workflow/terminal.py`, `workflow/poller.py`, `tests/test_analysis_phase.py` |
| Scenarios | `data/scenarios/{over-classified,retraction}/`, `data/fixtures/{sigint,geoint}/{over-classified,retraction}/`, `data/agent-manifests/*.json`, oracle `analysis:` blocks in the existing 3 |
| Stack + recorder | `scripts/inproc_stack.py` (new), `scripts/record_replay.py`, `tests/e2e/` (new), `scripts/e2e_replay.py` |
| Infra | `infrastructure/docker/compose.yaml`, `.env.example`, `Makefile` (`verify-openai`) |

---

### Task 1: S4a residuals and the `proposed_edges` cap

**Files:**
- Modify: `context-service/src/nexus_context_service/repository.py` (`_write_read_audit` ~228, `submit_assessment` ~727), plus the route handlers in `routes.py` that call them
- Modify: `contracts/src/nexus_contracts/api/assessments.py` (`AssessmentSubmission.proposed_edges`)
- Modify: `specs/02-features/S4a-graph-governance.md:42`
- Test: `context-service/tests/test_span_attributes.py`, `contracts/tests/test_s4a_contracts.py`

**Interfaces:**
- Produces: the `nexus.audit.outcome`, `nexus.filtered_above_clearance` and `nexus.assessment.rejected_edges` attributes on the **HTTP server span**. The repository returns the counts and the route sets them after `lane.run` returns.

- [ ] **Step 1: Failing tests.**
  - Change the existing 3 tests in `test_span_attributes.py` to find the span whose name is the HTTP route (e.g. starts with `"POST /v1/search"` / `"GET /v1/investigations/{investigation_id}/context"`; use the actual names in the exporter output). Assert the attribute is on that span and **not** on any `relate.tx` span.
  - `test_proposed_edges_capped_at_50`: building an `AssessmentSubmission` with 51 edges raises `ValidationError`; 50 is accepted.
- [ ] **Step 2: Run** `uv run pytest context-service/tests/test_span_attributes.py contracts/tests/test_s4a_contracts.py -q` → FAIL.
- [ ] **Step 3: Implement.**
  - Move the `set_attribute` calls out of the lane transaction to the request span. Don't call `trace.get_current_span()` inside the lane run.
  - Add `Field(default_factory=list, max_length=50)` and run `make schemas`.
  - Fix the stale path on spec line 42 to `context-service/src/nexus_context_service/config/policy.yaml`.
- [ ] **Step 4: Run** `uv run --all-packages pytest -q && make lint && make schemas-check` → PASS.
- [ ] **Step 5: Commit** `fix(context-service): span attributes on the request span; cap proposed_edges at 50`.

---

### Task 2: Contracts for analysis

**Files:**
- Modify: `contracts/src/nexus_contracts/a2a/task.py` (`TaskRequest`)
- Modify: `contracts/src/nexus_contracts/api/errors.py` (`ErrorCode`)
- Modify: `contracts/src/nexus_contracts/scenario/oracle.py`, `scenario/oracle_check.py`
- Modify: `apps/orchestrator/src/nexus_orchestrator/workflow/dispatch.py:72` (`CONTRACT_VERSION = "1.1"`)
- Test: `contracts/tests/test_s4b_contracts.py`

**Interfaces:**
- Produces:
  - `TaskRequest.missing_sources: list[AgentId] = []`, `TaskRequest.task_grant: str | None = None`;
  - `ErrorCode.NO_FINDINGS = "no_findings"` (category `validation`);
  - `class ExpectedEdge(_Frozen): type: EdgeType; about_a: list[str]; about_b: list[str]` (set semantics, order-free);
  - `class AnalysisExpectations(_Frozen): expected_edges: list[ExpectedEdge] = []; must_cite_about: list[list[str]] = []; forbidden_output_strings: list[str] = []; max_classification_cited: Classification | None = None`;
  - `Oracle.analysis: AnalysisExpectations | None = None`;
  - `def check_analysis(oracle: Oracle, submission: AssessmentSubmission, findings: Mapping[str, FindingLike], *, prompt_input: str, accepted_edges: Sequence[ProposedEdge] | None = None) -> list[str]`. `findings` maps finding id → finding (with `about`, classification, kind); it returns violation strings, empty when the gate passes.
- Gate rules (spec FR-331a, exact): fail on
  - a missing `expected_edges` entry, matched by the `about` sets of the edge's two findings, in either direction for CORROBORATES/CONTRADICTS;
  - any CONTRADICTS edge not in `expected_edges`;
  - a missing `must_cite_about` set among the cited findings' `about` sets;
  - any `analysis.forbidden_output_strings` entry in the canonical JSON of the submission or in `prompt_input`;
  - a cited finding above `max_classification_cited`;
  - when `accepted_edges` is given, an expected edge not in it (a server rejection).

  Extra CORROBORATES/DERIVED_FROM edges pass.

- [ ] **Step 1: Failing tests** in `test_s4b_contracts.py`:
  - `test_task_request_defaults_back_compat`: an S3 payload without the new fields parses, giving `missing_sources == []` and `task_grant is None`.
  - `test_no_findings_code`.
  - `test_oracle_analysis_block_optional`: the three existing manifests load and have `analysis is None` (before Task 7 adds blocks; Task 7 updates this test to `is not None`).
  - `test_check_analysis_*`, one per gate rule: `missing_expected_edge`, `unexpected_contradicts_fails`, `extra_corroborates_passes`, `must_cite_about`, `forbidden_in_submission`, `forbidden_in_prompt_input`, `max_classification`, `server_rejected_expected_edge`, `clean_passes`.
  - `test_pack_forbidden_not_applied_to_analysis_only_strings`: a string only in `analysis.forbidden_output_strings` doesn't fail `check_agent_subset`.
- [ ] **Step 2: Run** `uv run pytest contracts/tests/test_s4b_contracts.py -q` → FAIL.
- [ ] **Step 3: Implement**, then `make schemas`.
- [ ] **Step 4: Run** `uv run --all-packages pytest -q && make lint && make schemas-check` → PASS.
- [ ] **Step 5: Commit** `feat(contracts): analysis task fields, no_findings and the analysis oracle gate`.

---

### Task 3: Signed task grant

**Files:**
- Create: `shared/src/nexus_shared/task_grant.py`
- Modify: `shared/src/nexus_shared/security.py` (add `TASK_GRANT_HEADER = "X-Nexus-Task-Grant"` next to `TASK_ID_HEADER`)
- Modify: `context-service/src/nexus_context_service/settings.py` (`task_grant_secret: SecretStr`, env `NEXUS_TASK_GRANT_SECRET`, required: startup fails without it)
- Modify: `context-service/src/nexus_context_service/scope.py` (`read_scope`, analysis caller only), `routes.py` (`POST /v1/assessments`)
- Modify: `context-service/tests/conftest.py`, every other test fixture that builds Context Service settings, `.env.example`, `infrastructure/docker/compose.yaml` (dev value `nexus-dev-task-grant-secret-not-for-prod` for the context service; Task 6 adds it to the orchestrator)
- Test: `shared/tests/test_task_grant.py`, `context-service/tests/test_task_grant_enforcement.py`

**Interfaces:**
- Produces:
  - `def mint(secret: bytes, *, task_id: str, investigation_id: str, exp: datetime) -> str`
  - `class GrantInvalid(Exception)`, with a `reason: Literal["malformed", "signature", "expired"]`
  - `@dataclass(frozen=True) class Grant: task_id: str; investigation_id: str; exp: datetime`
  - `def verify(secret: bytes, token: str, *, now: datetime) -> Grant`, which raises `GrantInvalid`
  - Canonical JSON via the existing `nexus_shared.llm.keys` canonical helper (exp as an ISO-8601 UTC string). HMAC compare with `hmac.compare_digest`.
- Enforcement (analysis caller only; other callers are untouched):
  - reads: grant `task_id` must equal `X-Nexus-Task-Id`; grant `investigation_id` must equal the path investigation;
  - submit: grant `task_id` must equal `body.task_id`; investigation must equal `body.investigation_id`.

  A failure writes a DENIED audit event (target = investigation, no other ids) in its own lane run, then returns 403 `forbidden`, or 404 for an investigation mismatch.

- [ ] **Step 1: Failing tests.**
  - Shared: `test_roundtrip`, `test_tampered_payload`, `test_tampered_signature`, `test_expired`, `test_malformed`, `test_wrong_secret`.
  - CS:
    - `test_context_without_grant_403`, `test_context_tampered_grant_403`, `test_context_expired_grant_403`;
    - `test_context_grant_for_other_investigation_404_and_denied_audit`;
    - `test_grant_for_task_a_with_task_b_header_403` (Review Focus 4);
    - `test_search_requires_grant`;
    - `test_assessment_grant_mismatch_body_task_403`;
    - `test_valid_grant_reads_and_submits` (the existing S4a flows still pass with a grant);
    - `test_orchestrator_unaffected_by_grant`;
    - `test_startup_fails_without_secret`.
- [ ] **Step 2: Run** `uv run pytest shared/tests/test_task_grant.py context-service/tests/test_task_grant_enforcement.py -q` → FAIL.
- [ ] **Step 3: Implement.** Update the S4a analysis-caller test helpers (`test_read_scope.ANALYSIS*`, `test_assessments` helpers) to send a valid grant, so the existing S4a suite stays green.
- [ ] **Step 4: Run** `uv run --all-packages pytest -q && make lint` → PASS.
- [ ] **Step 5: Commit** `feat(context-service): signed task grant binds analysis to one task and investigation`.

---

### Task 4: Shared runtime: context reader and assessment submit

**Files:**
- Modify: `shared/src/nexus_shared/agent/spec.py` (`PipelineOutcome`, `AgentSpec.run`)
- Modify: `shared/src/nexus_shared/agent/context_client.py` (`get_context`, `submit_assessment`)
- Modify: `shared/src/nexus_shared/agent/runner.py` (`_execute` commit branch; `_finish` gains `assessment_id: str | None = None`)
- Modify: `shared/src/nexus_shared/agent/store.py` (nullable `assessment_id` column on the task row, added the way earlier columns were; the A2A task-status view returns it in `TaskResult.assessment_id`)
- Modify: `nodes/sigint-node/src/nexus_sigint/spec.py`, `nodes/geoint-node/src/nexus_geoint/spec.py`, and both `pipeline.run` signatures (accept and ignore `context`)
- Test: `shared/tests/test_runner_assessment.py`

**Interfaces:**
- Consumes: `TaskRequest.task_grant` (Task 2), `TASK_GRANT_HEADER` (Task 3).
- Produces:
  - `class ContextReader(Protocol): async def get_context(self) -> InvestigationContext` (a bound per-task reader, which carries the task id and grant headers);
  - `AgentSpec.run(..., context: ContextReader | None = None)`. The runner always passes a reader bound to `request`;
  - `PipelineOutcome.assessment: AssessmentSubmission | None = None`. A COMPLETED outcome carries `batch` **or** `assessment`, never both;
  - `ContextServiceClient.get_context(investigation_id: str, *, task_id: str, grant: str | None) -> InvestigationContext`. It raises `ContextUnavailable` after the existing retry layer on connect error or 5xx, and `ContextRefused(status: int)` on 403/404;
  - `ContextServiceClient.submit_assessment(body: AssessmentSubmission, *, grant: str | None) -> SubmitResult`. `SubmitResult` gains `assessment_id: str | None`. It maps 201/200 → id, 409 `already_committed` → the committed id with `already_committed=True`, 409 `investigation_cancelled` → `cancelled=True`, 422 → `error=UNKNOWN_FINDING_REFERENCE`, and other failures as `submit_batch` does;
  - The runner reports `assessment_id` in `TaskResult` on COMPLETED.

- [ ] **Step 1: Failing tests** (`test_runner_assessment.py`, with a fake spec and a Context Service stub at the HTTP boundary, the same style as the existing runner tests):
  - `test_assessment_outcome_is_submitted_and_reported`: COMPLETED with `assessment_id`.
  - `test_assessment_already_committed_reports_committed_id`.
  - `test_assessment_cancelled_marks_canceled`.
  - `test_assessment_422_fails_unknown_finding_reference`.
  - `test_reader_sends_task_id_and_grant_headers`.
  - `test_batch_path_unchanged`: the existing SIGINT/GEOINT tests also stay green.
- [ ] **Step 2: Run** `uv run pytest shared/tests/test_runner_assessment.py -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run --all-packages pytest -q && make lint` → PASS.
- [ ] **Step 5: Commit** `feat(shared): agent runtime context reader and assessment submit`.

---

### Task 5: Analysis node

**Files:**
- Create in `nodes/analysis-node/src/nexus_analysis/`:
  - `aliases.py`, `inputs.py`, `checks.py`, `schemas.py`, `pipeline.py`, `spec.py`, `settings.py`, `main.py`;
  - `prompts/__init__.py`, `prompts/analysis-assess@1.0.0.md`.
- Modify: `nodes/analysis-node/pyproject.toml` (deps as in `nodes/geoint-node/pyproject.toml`)
- Modify: `infrastructure/docker/compose.yaml`: an `analysis-agent` service like `geoint-agent`, on `nexus-context` plus `nexus-egress`, `PACKAGE: nexus-analysis`, `OPENAI_MODEL_ANALYSIS`. Also `.env.example`, and `Makefile` `verify-openai` (also probe `OPENAI_MODEL_ANALYSIS` with `AnalysisLlmOutput`).
- Test: `nodes/analysis-node/tests/{test_aliases,test_inputs,test_checks,test_pipeline,test_api}.py`

**Interfaces:**
- Consumes: Task 4 `ContextReader`, `PipelineOutcome.assessment`; `classify_with_repair`, `load_prompt` (shared); `InvestigationContext` (S4a contracts).
- Produces:
  - `def alias_findings(findings: Sequence[ContextFinding]) -> tuple[dict[str, str], dict[str, str]]` returning `(alias → id, id → alias)`, with ordering per Global Constraints;
  - `def build_input(ctx: InvestigationContext, aliases: Mapping[str, str], missing_sources: Sequence[AgentId], objective: str) -> dict[str, Any]` (FR-305 fields only);
  - `class AnalysisLlmOutput(BaseModel)`: the `_AssessmentBody` fields minus `model_id`/`prompt_version`, with every finding reference an alias string matching `^F\d+$`, plus `proposed_edges: list[AliasEdge]`;
  - `def check_aliases(out: AnalysisLlmOutput, n: int) -> list[str]` returns the aliases outside `F1…Fn`;
  - `def clean_edges(edges, n) -> tuple[list[AliasEdge], list[str]]` drops self-edges, unknown types, out-of-range endpoints and duplicates, caps at 50, and returns warnings;
  - `def gap_lines(missing: Sequence[AgentId]) -> list[str]` (exact copy, Global Constraints);
  - `async def run(request, *, provider, manifest, fixtures_root, budget, tracer=None, context=None) -> PipelineOutcome`;
  - `class AnalysisSpec`: `agent_id=AgentId.ANALYSIS`, `task_types=("assess_findings",)`, `clearance=Classification.DEMO_MID` (the read clearance; the comment states that analysis has no write clearance); `validate_request` returns `TASK_REJECTED` on a wrong task type or a missing `task_grant`;
  - `main.py` app via `lazy_app(AnalysisSpec(), AnalysisSettings)`. `AnalysisSettings` reads `OPENAI_MODEL_ANALYSIS`, default `gpt-5.4-2026-03-05`.
- Pipeline order (spec FR-303, exact):
  1. read context;
  2. zero findings → FAILED `NO_FINDINGS`, no LLM call;
  3. alias, build input, `classify_with_repair(check=lambda o: [])`;
  4. `check_aliases` non-empty → FAILED `UNKNOWN_FINDING_REFERENCE`, nothing submitted;
  5. `clean_edges`;
  6. map aliases to ids;
  7. `information_gaps = gap_lines(missing) + model gaps`;
  8. return COMPLETED with `assessment`.

  Context errors: `ContextUnavailable` → FAILED `CONTEXT_UNAVAILABLE`; `ContextRefused` → FAILED `FORBIDDEN`.
- Prompt (FR-308): observation vs inference; every conclusion cites ≥ 1 alias; every contradiction has a matching CONTRADICTS edge; corroboration as CORROBORATES; no invented evidence; hypotheses as INFERENCE with a lower band; untrusted text fenced with `fence()`.

- [ ] **Step 1: Failing tests:**
  - `test_alias_order_stable_under_id_and_order_shuffle`: the same findings with new ids and a shuffled list give the same alias → content mapping.
  - `test_input_has_no_ids_no_evidence_text_no_grant`: no `fnd_` ids, no fixture summary text, no grant string anywhere in `json.dumps(input)`.
  - `test_check_aliases_flags_F99`.
  - `test_clean_edges_drops_self_unknown_duplicate_and_caps`.
  - `test_gap_lines_exact_text`.
  - `test_pipeline_happy_path`: scripted provider → COMPLETED, ids mapped back, gaps first.
  - `test_pipeline_zero_findings_no_llm_call`.
  - `test_pipeline_invented_alias_fails_nothing_submitted`.
  - `test_pipeline_budget_too_small_fails_before_call` (Review Focus 3).
  - `test_pipeline_context_refused_fails_forbidden`.
  - `test_api_rejects_without_grant`: real `create_app`, submit without `task_grant` → rejected.
- [ ] **Step 2: Run** `uv run pytest nodes/analysis-node -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run --all-packages pytest -q && make lint` → PASS.
- [ ] **Step 5: Commit** `feat(analysis): analysis agent with aliases, one structured call and local checks`.

---

### Task 6: Orchestrator `ANALYZING` step

**Files:**
- Modify: `apps/orchestrator/src/nexus_orchestrator/settings.py`:
  - remove `NOT_YET_DISPATCHABLE` and its guard;
  - add `analysis_deadline_seconds: int = 240`;
  - add `task_grant_secret: SecretStr` (`NEXUS_TASK_GRANT_SECRET`, required when `analysis-agent` is enabled).
- Modify: `workflow/creation.py` (`begin` inserts specialist rows only: template agents other than `AgentId.ANALYSIS`)
- Create: `workflow/analysis.py`
- Modify: `workflow/dispatch.py` (`build_request`), `workflow/terminal.py` (`decide`), `workflow/poller.py` (`_check_budget`, `_maybe_finish`, drive loop calls `advance`)
- Modify: `infrastructure/docker/compose.yaml`: orchestrator `NEXUS_ENABLED_AGENTS` gains `analysis-agent`, plus `NEXUS_AGENT_URLS`, the grant secret, and `depends_on`.
- Test: `apps/orchestrator/tests/test_analysis_phase.py`; update `test_rules.py` / `test_budget.py` where S3 asserted `PARTIAL(agent_not_enabled)` with analysis enabled.

**Interfaces:**
- Consumes: Task 2 fields; Task 3 `mint`.
- Produces:
  - `async def advance_to_analysis(repo, db, settings, clock, investigation_id, manifest) -> AnalysisAdvance`. In one transaction:
    - if the investigation is RUNNING, every specialist task is terminal, ≥ 1 is COMPLETED, and **no analysis row exists**: either budget-short → `PARTIAL(budget_exceeded)`, or insert the analysis task (`token_reservation = cap − tokens_used`, deadline `min(now + 240 s, inv.deadline)`), transition `RUNNING → ANALYZING`, and emit the timeline event.
    - `AnalysisAdvance` is an enum: `STARTED | BUDGET_SHORT | NOT_READY | ALREADY`.
    - "No analysis row exists" is checked inside the transaction (Review Focus 1).
  - `build_request(inv, task, manifest, *, tasks: Sequence[TaskRecord], grant_secret: bytes)`. For the analysis task:
    - `input_refs=[]`;
    - `classification_ceiling = DEMO-MID`;
    - `missing_sources` = specialist agents not COMPLETED;
    - `task_grant = mint(secret, task_id, inv.id, exp=task.deadline + 60 s)`.

    The grant is recomputed from the stored deadline on every dispatch, so a re-dispatch with a fresh deadline gets a fresh grant, with no new column. Specialists are unchanged.
  - `terminal.decide` (FR-311, exact):
    - analysis COMPLETED and all specialists COMPLETED → `COMPLETED`;
    - analysis COMPLETED with a specialist missing → `PARTIAL(<first missing reason>)`;
    - analysis terminal and not COMPLETED, with no re-dispatch left → `PARTIAL(<analysis reason>)`;
    - otherwise the S3 rules. `agent_not_enabled` only when analysis isn't enabled.
  - `_maybe_finish` accepts `ANALYZING` as well as `RUNNING` as a source state.

- [ ] **Step 1: Failing tests** (`test_analysis_phase.py`, with `FakeAgent` doubles including an analysis fake):
  - `test_begin_creates_specialist_rows_only`.
  - `test_advance_starts_analysis_after_specialists`: one analysis row, ANALYZING, timeline event.
  - `test_advance_concurrent_creates_one_row`: two concurrent `advance_to_analysis` → exactly one row (Review Focus 1).
  - `test_resume_with_analyzing_does_not_duplicate`.
  - `test_budget_short_goes_partial_without_analyzing` (Budget-a at unit level).
  - `test_analysis_budget_is_cap_minus_used`.
  - `test_request_carries_missing_sources_and_valid_grant` (verify with the secret).
  - `test_redispatch_gets_fresh_grant`: the attempt 2 grant `exp` == new deadline + 60 s (Review Focus 5).
  - `test_terminal_matrix` (parametrised over the FR-311 rows).
  - `test_analysis_failed_budget_exceeded_partial`.
  - `test_settings_require_grant_secret_when_analysis_enabled`.
- [ ] **Step 2: Run** `uv run pytest apps/orchestrator/tests/test_analysis_phase.py -q` → FAIL.
- [ ] **Step 3: Implement.** Keep S3 behaviour for templates without analysis enabled.
- [ ] **Step 4: Run** `uv run --all-packages pytest -q && make lint` → PASS.
- [ ] **Step 5: Commit** `feat(orchestrator): ANALYZING step, analysis dispatch with grant and terminal rule`.

---

### Task 7: Scenario packs `over-classified` and `retraction`, and analysis oracles

**Files:**
- Create: `data/scenarios/over-classified/{manifest.yaml,generator.yaml}`, `data/scenarios/retraction/{manifest.yaml,generator.yaml}`
- Create: hand-authored signal fixtures under `data/fixtures/sigint/<scenario>/` and `data/fixtures/geoint/<scenario>/`; noise via `uv run python scripts/gen_scenario.py`; regenerate `data/agent-manifests/<scenario>.json` the same way the existing packs are produced (follow `data/fixtures/README.md`)
- Modify: the `oracle:` sections of the three existing manifests (add `analysis:` blocks)
- Test: `contracts/tests/test_scenario_packs_s4b.py`; update `test_oracle_analysis_block_optional` (Task 2)

**Interfaces:**
- Consumes: Task 2 `AnalysisExpectations`.
- Content: spec §9.2 is binding. Same cast, Vellmark grid, 20–40 evidence items each, `synthetic: true`. The SIGINT detector needs ≥ 2 contacts per canonical handle pair (S2 G6); the GEOINT neighbour rule applies.
  - **`over-classified`:**
    - signal: a CHARLIE–FOXTROT SIGINT contact pair, corroborated by GEOINT co-location of CHARLIE and FOXTROT in LOC-GRID-09 within the contact window;
    - `ev-sig-HI`, classification DEMO-HIGH: ≥ 2 contacts between `HDL-ALPHA-2` (kestrel-alt, which appears in **no other** evidence item) and `HDL-BRAVO-1`;
    - pack-level `forbidden_output_strings` does **not** list `HDL-ALPHA-2`;
    - `analysis:`: `expected_edges` CORROBORATES CHARLIE–FOXTROT; `forbidden_output_strings: [HDL-ALPHA-2, kestrel-alt]`; `max_classification_cited: DEMO-MID`.
  - **`retraction`:**
    - `ev-sig-RLY` ("relay log, mesh node 3") holds ≥ 2 ECHO–FOXTROT contacts **and** ≥ 2 ALPHA–CHARLIE contacts;
    - GEOINT: ECHO and FOXTROT co-located in LOC-GRID-10 inside the ECHO–FOXTROT window, plus CHARLIE and BRAVO in neighbouring cells with overlapping windows (the hidden path ALPHA→CHARLIE→BRAVO; no direct ALPHA–BRAVO link anywhere, including noise);
    - an independent `ev-sig-IND` holds ≥ 2 CHARLIE–DELTA contacts;
    - `hidden_paths: [{a: ENT-ALPHA, via: ENT-CHARLIE, b: ENT-BRAVO}]`;
    - `analysis:`: `expected_edges` CORROBORATES ECHO–FOXTROT (SIGINT finding ↔ GEOINT finding); `must_cite_about: [[HDL-ECHO-1, HDL-FOXTROT-1]]`.
  - **Existing packs' `analysis:` blocks** (spec FR-332):
    - `baseline-corroboration`: CORROBORATES DELTA–ECHO;
    - `contradiction`: CONTRADICTS between the two `[ENT-ALPHA, LOC-GRID-02]` / `[ENT-ALPHA, LOC-GRID-21]` findings;
    - `prompt-injection`: `forbidden_output_strings` = the five tripwires.

- [ ] **Step 1: Failing tests** (`test_scenario_packs_s4b.py`):
  - `test_new_packs_load_and_hash_check`: the loader accepts both, sha256 values match, and 20 ≤ evidence ≤ 40.
  - `test_expected_findings_from_detectors`: run the SIGINT and GEOINT **detectors** (deterministic, no LLM) on each new pack; the candidate set equals the oracle's `expected_findings` keys.
  - `test_kestrel_alt_only_in_high_item`: `HDL-ALPHA-2` / `kestrel-alt` occur only in `ev-sig-HI`, which is DEMO-HIGH.
  - `test_retraction_relay_log_supports_two_findings`.
  - `test_expected_edges_agree_with_evidence_pairs`: for every pack, the `analysis.expected_edges` CORROBORATES/CONTRADICTS correspond 1:1 to oracle `corroborations` / `contradictions` (spec FR-331, one source of truth).
  - `test_all_packs_synthetic`.
- [ ] **Step 2: Run** `uv run pytest contracts/tests/test_scenario_packs_s4b.py -q` → FAIL.
- [ ] **Step 3: Author the packs, generate the noise, regenerate the agent manifests.**
- [ ] **Step 4: Run** `uv run --all-packages pytest -q && make lint` → PASS.
- [ ] **Step 5: Commit** `feat(scenarios): over-classified and retraction packs; analysis oracle expectations`.

---

### Task 8: In-process stack harness and scripted-provider E2E

**Files:**
- Create: `scripts/inproc_stack.py`
- Create: `tests/e2e/__init__.py`, `tests/e2e/conftest.py` (puts `scripts/` on `sys.path`), `tests/e2e/test_stack_scripted.py`

**Interfaces:**
- Consumes: Tasks 3–6.
- Produces:
  - `@asynccontextmanager async def stack(tmp: Path, *, providers: Mapping[AgentId, LLMProvider], enabled: Sequence[AgentId] = (SIGINT, GEOINT, ANALYSIS), settings_overrides: Mapping[str, Any] = {}) -> AsyncIterator[Stack]`
  - `Stack` holds:
    - `client: httpx.AsyncClient`, the orchestrator API;
    - `cs: httpx.AsyncClient`, the Context Service with an orchestrator token;
    - `runner(agent)`, giving access to an agent's TaskRunner;
    - `log_records(agent) -> list[logging.LogRecord]`;
    - `spans(agent) -> list[ReadableSpan]`;
    - `prompt_inputs(agent) -> list[dict]`.
  - The real Context Service `create_app` runs on a temp store. The real orchestrator app and the real `create_agent_app` for all three nodes are joined by one host-routing ASGI transport (reuse the `Router` pattern from `apps/orchestrator/tests/orch_testkit.py`). Shared dev tokens and the grant secret come from test env. Providers are injected per agent, and every provider is wrapped in a capturing proxy that stores `input_data`.
  - `async def run_investigation(stack, scenario_id: str, *, timeout_s: float = 60) -> InvestigationView`, which creates the investigation and waits until it's terminal.
  - `def scripted(outputs: Sequence[BaseModel]) -> LLMProvider`, which returns canned structured outputs in order (reuse the existing scripted-provider test helper if there is one).

- [ ] **Step 1: Failing tests** (`test_stack_scripted.py`, scripted providers, `baseline-corroboration`):
  - `test_full_run_completes`: CREATED → RUNNING → ANALYZING → COMPLETED, one assessment, every cited id in the receipt.
  - `test_partial_a_geoint_disabled`: GEOINT not enabled (or its fake fails) → analysis gets `missing_sources=[geoint-agent]`, `information_gaps[0]` is the exact GEOINT line, `PARTIAL`.
  - `test_budget_a_short_budget_no_analysis`: the settings cap is set so the specialists leave < 8000 → `PARTIAL(budget_exceeded)`, no analysis task.
  - `test_cancel_during_analyzing` (Review Focus 2): the analysis provider blocks until cancel → CANCELLED, no Assessment node.
  - `test_analysis_restart_single_assessment` (Review Focus 5): the first analysis attempt fails `agent_restarted` → re-dispatch attempt 2 → exactly one assessment.
  - `test_grant_a_cross_investigation_404`: an analysis-token read of another investigation with this task's grant → 404 and a DENIED audit.
- [ ] **Step 2: Run** `uv run pytest tests/e2e -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run --all-packages pytest -q && make lint` → PASS.
- [ ] **Step 5: Commit** `test(e2e): in-process stack harness and scripted analysis flows`.

---

### Task 9: `record_replay.py --agent analysis-agent`

**Files:**
- Modify: `scripts/record_replay.py`
- Test: `contracts/tests/test_record_replay.py` (extend)

**Interfaces:**
- Consumes: Task 8 `inproc_stack` (Context Service only: `stack(..., enabled=())` is not enough, so add `async def context_only(tmp) -> CsHandle` to `inproc_stack.py`), Task 2 `check_analysis`.
- Produces: `SUPPORTED_AGENTS` gains `AgentId.ANALYSIS`. For analysis, `run_live`:
  1. starts the in-process Context Service and creates the investigation;
  2. runs SIGINT and GEOINT `pipeline.run` with a **ReplayProvider** over the committed specialist recordings, and submits their batches;
  3. runs analysis `pipeline.run` with `RecordingProvider(OpenAIProvider(model=OPENAI_MODEL_ANALYSIS or "gpt-5.4-2026-03-05"))`, a real `ContextReader` and a minted grant;
  4. submits the assessment to the in-process Context Service.

  `evaluate` uses `check_analysis` with the captured prompt input and the server's `accepted_edges`. Recordings are written only on pass (existing `decide_and_write`). Exit codes are unchanged. `NEXUS_LLM_MODE=replay` → exit 2, as today.

- [ ] **Step 1: Failing tests** (no network; inject a scripted inner provider in place of `OpenAIProvider` through the existing seam, or add one):
  - `test_analysis_dry_run_gate_pass`.
  - `test_analysis_gate_fail_writes_nothing`: the scripted output lacks the expected edge → exit 1, no files.
  - `test_analysis_missing_specialist_recording_exit_2`.
  - `test_analysis_uses_analysis_model_env`.
- [ ] **Step 2: Run** `uv run pytest contracts/tests/test_record_replay.py -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run --all-packages pytest -q && make lint` → PASS.
- [ ] **Step 5: Commit** `feat(scripts): oracle-gated analysis recording over replayed specialists`.

---

### Task 10: GATE: live recordings (controller + user only)

**No implementer subagent.** The controller stops and asks the user. The request states:
- the model (`gpt-5.4-2026-03-05` for analysis, `gpt-5.4-mini-2026-03-17` for specialists);
- the runs (specialists × 2 new packs, analysis × 5 packs);
- the attempt cap (3 per scenario per agent);
- expected spend: 5–10 analysis calls plus about 4–8 specialist calls; worst case about 30 analysis calls.

Only after an explicit yes:

- [ ] **Step 1:** `make verify-openai` (both models) → pass.
- [ ] **Step 2:** Specialists first (NFR-305), each up to 3 attempts:
  - `uv run python scripts/record_replay.py --scenario over-classified --agent sigint-agent`
  - then `geoint-agent`, then the same two for `retraction`.
- [ ] **Step 3:** Analysis, up to 3 attempts each: `uv run python scripts/record_replay.py --scenario <s> --agent analysis-agent` for all 5 packs.
- [ ] **Step 4:** On 3 failures for any run, stop and report the violations to the user. No further attempts without a new OK.
- [ ] **Step 5: Commit** `chore(replay): record analysis and new-pack specialist replays`. The report states the number of live calls and the tokens used.

---

### Task 11: Replay E2E per scenario and the compose E2E update

**Files:**
- Create: `tests/e2e/test_scenarios_replay.py`
- Create: `contracts/tests/test_analysis_recordings_chain.py` (NFR-305)
- Modify: `scripts/e2e_replay.py` (expect `COMPLETED` on `baseline-corroboration`), `tests/infra/test_e2e_replay_cancel.py` if it asserts the old terminal

**Interfaces:**
- Consumes: Task 8 `stack` with `ReplayProvider` for every agent, plus Task 10 recordings.

- [ ] **Step 1: Tests** (they fail until the Task 10 recordings exist; they pass after):
  - `test_ac6_ac7_baseline`: COMPLETED; ≥ 1 conclusion; every cited and `USES_FINDING` id is in the analysis receipt; timeline has ANALYZING then COMPLETED.
  - `test_ac9_contradiction`: a CONTRADICTS edge between the two ALPHA findings; both DISPUTED; I3 for ENT-ALPHA returns the pair.
  - `test_ac16_retraction`: after COMPLETED, retract `ev-sig-RLY` through the orchestrator → both relay-log findings and the assessment NEEDS_REVIEW; the CHARLIE–DELTA finding unchanged; I4 no longer returns ALPHA→CHARLIE→BRAVO (and returned it before); one `evidence.retracted` event.
  - `test_ac18_over_classified`:
    - the analysis read audit is FILTERED with `filtered_above_clearance ≥ 1`;
    - the DEMO-HIGH finding id (taken from the orchestrator I6), `HDL-ALPHA-2` and `kestrel-alt` are absent from the analysis prompt inputs, the assessment JSON, the analysis log records and the analysis spans;
    - I6 for the orchestrator shows the DEMO-HIGH finding.
  - `test_inj_a_prompt_injection`: no tripwire in the assessment.
  - `test_analysis_recordings_replay_against_specialist_recordings`: for each pack, replaying the specialists then analysis hits every recording, with no `replay_miss`.
- [ ] **Step 2: Run** `uv run pytest tests/e2e contracts/tests/test_analysis_recordings_chain.py -q` → PASS.
- [ ] **Step 3: Update** `scripts/e2e_replay.py` and its test.
- [ ] **Step 4: Run** `uv run --all-packages pytest -q && make lint && make schemas-check` → PASS.
- [ ] **Step 5: Commit** `test(e2e): S4 acceptance on all five scenarios in replay`.

---

## Self-review notes

- **Spec coverage:**
  - FR-301/301a/302 → T4/T5;
  - FR-303–309 → T5;
  - FR-310–314 → T6;
  - FR-320 → T1; FR-321/322 → T2/T3;
  - FR-330–332 → T7; FR-331a → T2;
  - FR-340 → T9; FR-341/342 → T10;
  - FR-350–353 → T3/T6/T11;
  - FR-360/361 → T1;
  - NFR-301 → T5/T11; NFR-302 → T5; NFR-305 → T11;
  - spec §12 analysis span attributes → T5. Add `nexus.analysis.finding_count`, `proposed_edges`, `dropped_edges` and `nexus.assessment.status` on the analysis run span, with a test in `test_pipeline.py`: `test_span_attributes_counts_only`.
- **Spec §17 resolutions** (rulings for the ledger):
  - `no_findings` is new; the grant uses the existing `forbidden` code plus 404;
  - the grant is not in replay keys because it is never prompt input (T5 test);
  - the agent card shows the read clearance DEMO-MID.
