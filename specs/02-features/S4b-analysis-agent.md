# S4b: Analysis agent, `ANALYZING` step and the S4 scenarios

> **Status: Approved (2026-11-28).**

| Field | Value |
|---|---|
| Slice | S4, second half (spec §18 S4, 6–7 d for the whole slice; S4b is about 3–4 d) |
| Branch | `feat/s4b-analysis-agent`, stacked on `feat/s4a-graph-governance` (PR #4) |
| Exit ACs | AC6 and AC7 (full); AC9, AC16 and AC18 end to end, server side (S5 adds the Playwright half) |
| Template | spec §19.3 |
| Governing ADRs | 003 (B6 assessment submission), 006 (E1 aliases, E2 replay keys, E5/E8 oracle-gated recording), 008 (F5 token reservations, F6 deadline) |
| Builds on | `specs/02-features/S4a-graph-governance.md`, the shared agent runtime `shared/src/nexus_shared/agent/` (S3a), `scripts/record_replay.py` (S2) |

Spec references point to `specs/00-product/Nexus_MVP_Architecture_and_Design_Specification.md` v1.3. "verify" marks a claim about a library or about existing code that was not checked while drafting.

---

## 0. Headline

The last agent joins and the MVP story runs end to end: create an investigation, two specialists run, then **analysis correlates their findings into an assessment**, and you can inspect it.

- The Analysis node reads its governed context once, makes **one** structured LLM call over aliased findings, checks the result locally, and submits through `POST /v1/assessments`.
- The orchestrator gains the `ANALYZING` step and the first real `COMPLETED` investigation.
- Two new scenario packs, `retraction` and `over-classified`, join the existing three, so every MVP demo beat has its own seeded story.
- A signed **task grant** ties an analysis token to one investigation and one task.

Decisions made in the brainstorm (2026-11-28):

1. **Fixed read, then one LLM call (approach A).** The agent never drives retrieval. It does one `GET /v1/investigations/{id}/context`, then one model call, which keeps live and replay on one code path with one recording per scenario.
   - Rejected: a multi-turn `/search` tool loop. That means several calls, a receipt that changes from run to run, fragile replay and 3–5× the cost. Parked as the S6/P1 upgrade if the demo needs visible "investigating".
2. **Analysis runs on whatever finished** (spec §8.4, unchanged). It runs if at least one specialist COMPLETED. Missing specialists become `information_gaps`, and the investigation ends PARTIAL.
3. **Signed task grant** (Good-to-have, accepted because it's cheap). The orchestrator HMAC-signs `(task_id, investigation_id, expiry)`. The Context Service rejects analysis reads and submits whose grant doesn't match. This closes the S4a final-review gap: "an analysis token can read every investigation."
4. **Seeded content serves the demo.** Each scenario carries one demo beat, and the five together cover the §24 storyline (§9.2).

---

## 1. Must-have vs Good-to-have

Rule: Must only if AC6, AC7, AC9, AC16 or AC18 needs it end to end, or the spec mandates it for P0. MVP = Must set.

| # | Feature | What | Impact | Effort / risk | M/G |
|---|---|---|---|---|---|
| 1 | Analysis node | `AnalysisSpec` on the shared runtime: read `/context`, alias, one LLM call, local checks, submit | AC6, AC7 | M / medium | **Must** |
| 2 | Prompt `analysis-assess@1.0.0` | Strict JSON schema over aliases. Observation vs inference, contradictions, edges, gaps | AC6, AC9 | M / medium (model quality) | **Must** |
| 3 | Aliases F1…Fn + agent-side validator | Spec §6.4 / ADR-006 E1, numbered by content hash | AC7, replay stability | S / low | **Must** |
| 4 | Orchestrator `ANALYZING` | Dispatch after the specialists finish (§8.4); `COMPLETED`/`PARTIAL` terminal rule; deadline 240 s; single re-dispatch | AC6 | M / medium (state machine) | **Must** |
| 5 | `missing_sources` on the task | Orchestrator passes the agents that didn't complete; the agent writes the gap lines itself, not the model | §8.4 gaps | S / low | **Must** |
| 6 | `proposed_edges` cap | `max_length=50` on `AssessmentSubmission.proposed_edges` | Lane safety (S4a final review) | XS / low | **Must** |
| 7 | `over-classified` scenario + recordings | DEMO-HIGH SIGINT evidence (§9.2) | AC18 E2E | S / low | **Must** |
| 8 | `retraction` scenario + recordings | One unreliable source supporting two findings (§9.2) | AC16 E2E | S / low | **Must** |
| 9 | Analysis recordings for all 5 scenarios | Oracle-gated live recording (beat-strict, up to 3 attempts each), **with your approval** | AC6, AC7, AC9, AC16, AC18 replayable | S / cost: 5–10 calls expected, 30 worst case | **Must** |
| 10 | Analysis oracle gate | `check_analysis` in `oracle_check`: corroboration/contradiction edges, cited ids, forbidden strings | Recording gate | S / low | **Must** |
| 11 | E2E tests per scenario | Orchestrator + 3 agents + Context Service in-process on replay | AC6, AC7, AC9, AC16, AC18 | M / medium | **Must** |
| 12 | Signed task grant | §6.6 | Closes cross-investigation reads | S / low | Good (accepted) |
| 13 | Span attributes on the request span | S4a residual: move `nexus.*` from `relate.tx` to the server span | §12 fidelity | XS | Good (folded into the first commit) |
| 14 | Spec S4a §4 line 42 stale path | One-line doc fix | Spec consistency | XS | Good (folded) |
| 15 | `SUPERSEDED` assessments | Not needed: a re-dispatch keeps the `task_id`, so the same idempotency key means at most one assessment | — | — | Parked |
| 16 | Multi-turn retrieval agent | Approach B | Demo flavour | L | Parked (P1) |
| 17 | `canary` scenario | AC14 | S6 | — | Out (S6) |

---

## 2. Context

- **S4a (PR #4)** built and tested the governed contract:
  - clearance-filtered and trust-filtered `/context` and `/search` with receipts;
  - `POST /v1/assessments` with the citation check, per-edge validation, CONTRADICTS → DISPUTED, and NEEDS_REVIEW on a retraction race;
  - retraction (I2) and the I1/I3/I4/I6 read views, plus the orchestrator proxies.

  Nothing calls them from an agent yet.
- **The shared agent runtime** (`nexus_shared.agent`, S3a) owns HTTP, auth, the task store, deadlines, telemetry and the Context Service submit. An `AgentSpec` supplies identity, `validate_request` and a pure `run` returning `PipelineOutcome`. Today `PipelineOutcome.batch` is a `FindingBatchRequest`; analysis submits an assessment instead (§6.1).
- **The orchestrator** can only end investigations PARTIAL/FAILED today (`workflow/terminal.py`): "§8.2 has no RUNNING→COMPLETED edge". The scenario templates already list `analysis-agent` with `token_share: 0.5` and `task_type: assess_findings`.
- `nodes/analysis-node` is an empty package skeleton.
- **The replay key** (`shared/llm/keys.py`) includes `normalized_input`, the exact prompt input. Analysis input is built from the specialists' findings, so **analysis recordings depend on the specialist recordings** of the same scenario (§7, NFR-305).

## 3. Goal

On every scenario in replay mode, an investigation runs `CREATED → RUNNING → ANALYZING → COMPLETED` (or PARTIAL with gaps). Its assessment:
- cites only finding ids that analysis retrieved for that task;
- proposes the corroboration and contradiction edges the oracle expects;
- never contains DEMO-HIGH content.

Retracting the seeded unreliable source then visibly flags the dependent findings and the assessment.

## 4. Scope

**In:** items 1–14 of §1, plus contract changes in §8.

**Out:**
- UI (S5);
- the canary scenario and telemetry dashboards (S6);
- the multi-turn agent (P1);
- SUPERSEDED;
- INFERENCE findings written as graph nodes. Analysis conclusions stay inside the Assessment, as in S4a decision 4.

---

## 5. Actors and dependencies

| Actor | Role in S4b |
|---|---|
| Orchestrator | Applies §8.4. Mints the task grant. Dispatches the analysis task with `missing_sources` and the grant. Polls it. Applies the terminal rule. |
| Analysis node | New service `analysis-agent` (compose), on `nexus-context` and, for live mode only, `nexus-egress` |
| Context Service | Verifies the grant on analysis reads and submits. Unchanged otherwise. |
| OpenAI | Live mode only. Replay in tests and CI (`NEXUS_LLM_MODE=replay`) |

---

## 6. Functional requirements

### 6.1 Analysis node

- **FR-301** `AnalysisSpec` implements the `AgentSpec` protocol:
  - `agent_id = analysis-agent`, `task_types = ("assess_findings",)`;
  - `clearance` = the analysis **read** clearance in `policy.yaml` (DEMO-MID). The analysis agent has no write clearance. The plan decides how the agent-card `clearance` field reads for a read-only caller, "verify".
- **FR-301a Context access.** `AgentSpec.run` gains a narrow, read-only `ContextReader` port, supplied by the runtime. It carries the task id and grant headers, and SIGINT and GEOINT ignore it. The runtime keeps owning HTTP; `run` never builds a client itself (builder-check D).
- **FR-302** The runtime generalises its submit step. `PipelineOutcome` carries either a findings batch or an `AssessmentSubmission`. The runtime submits with the same retry layer (§8.5: 2 retries on connect error/5xx, same idempotency key). A `409 already_committed` makes the agent report the committed `assessment_id` as its result (same as the findings batch). The SIGINT and GEOINT behaviour is unchanged, and their tests stay green.
- **FR-303** The pipeline runs these steps in order inside the task deadline (240 s, §8.5):
  1. `validate_request`: the `task_type` is `assess_findings` and a grant is present, else `TASK_REJECTED`.
  2. Read `GET /v1/investigations/{id}/context` with `X-Nexus-Task-Id` and `X-Nexus-Task-Grant` (§6.6).
  3. If `/context` returns zero findings, the task ends `FAILED(no_findings)` with no LLM call. Whether `no_findings` is a new `ErrorCode` or reuses an existing one is decided in the plan, "verify".
  4. Build the prompt input (FR-304) and make one LLM call with a strict schema and one repair (§8.5).
  5. Run the local checks (FR-306) and map aliases back to real ids.
  6. Add the deterministic gap lines (FR-307).
  7. Submit `POST /v1/assessments` once.
- **FR-304 Aliases (ADR-006 E1).**
  - Findings are numbered `F1…Fn` in ascending order of `sha256(canonical_json(finding_content))`. Finding content means statement, kind, confidence, band, classification, source agent, assertions and evidence refs, never ids or timestamps.
  - The model sees only aliases. Manifest ids (entities, evidence) are stable and are not aliased.
  - The same input gives the same aliases, so replay keys are stable across runs and across fresh finding ids.
- **FR-305 Prompt input** holds:
  - the investigation objective;
  - the aliased findings: statement, kind, confidence + band, source agent, classification, status, assertions with entity ids and windows, and evidence ids;
  - the manifest entities they mention (id, type, display name);
  - `missing_sources`.

  It holds no raw evidence text and no DEMO-HIGH material: the Context Service already filtered it, and the agent adds nothing. Evidence content stays out of the prompt; only structured fields and statements written by the specialists go in.
- **FR-306 Local checks**, after schema validation:
  - every alias the model used is in `F1…Fn`, else the whole task ends `FAILED(unknown_finding_reference)` with nothing submitted (spec §6.4);
  - every proposed edge has two distinct aliases and an allowed type (`CORROBORATES`, `CONTRADICTS`, `DERIVED_FROM`). A malformed edge is dropped and logged as a warning, and the rest goes ahead;
  - edges after dedup are capped at 50; any extra edges are dropped with a warning.

  The server-side check (S4a) stays authoritative. The local check only saves a wasted round-trip and catches invented aliases early.
- **FR-307 Gaps.** For each agent in `missing_sources`, the agent adds `"<agent display name> did not complete; its source is missing from this assessment."` to `information_gaps`. The text is fixed, so it's deterministic and not model-written. Model-written gaps follow it.
- **FR-308 Prompt `analysis-assess@1.0.0`** asks for `_AssessmentBody` in alias form plus `proposed_edges`:
  - separate observation from inference (`kind`);
  - every conclusion cites at least one alias;
  - every contradiction names two aliases **and** a matching `CONTRADICTS` edge is proposed (S4a G4: the server derives nothing from prose);
  - corroboration is proposed as `CORROBORATES`;
  - no invented evidence;
  - hypotheses are marked as INFERENCE with a lower band.

  Untrusted text is fenced, as in `sigint-classify`. The prompt lives in the node package and is versioned. `model_id` and `prompt_version` are stored on the assessment.
- **FR-309 Model.**
  - `OPENAI_MODEL_ANALYSIS=gpt-5.4-2026-03-05`, a pinned dated snapshot, never an alias (S2 rule). User decision, 2026-11-28.
  - `.env.example`, compose and `record_replay.py` gain the variable.
  - `make verify-openai` also probes it with the analysis schema. That probe must pass before the first analysis recording.
  - Specialists keep `OPENAI_MODEL_EXTRACT`.

### 6.2 Orchestrator

- **FR-310** When every specialist task is terminal:
  - **at least one COMPLETED, and the budget left is ≥ `NEXUS_MIN_ANALYSIS_TOKENS` (default 8000):** create the analysis task. It gets:
    - `attempt = 1`;
    - `token_budget = cap − Σ reported usage`. Main spec §8.5 / ADR-008 F5: unspent specialist budget flows to analysis; `token_share` 0.5 is not used for analysis;
    - a deadline of `min(now + 240 s, investigation deadline)`;
    - `missing_sources` = the specialists not COMPLETED;
    - a fresh grant (§6.6).

    Then dispatch it. The investigation moves `RUNNING → ANALYZING`, and a timeline event is emitted.
  - **at least one COMPLETED, but the budget left is below the minimum:** `RUNNING → PARTIAL(budget_exceeded)`, never entering ANALYZING (§8.5 "checks between tasks").
  - **none COMPLETED:** FAILED, as today.
- **FR-310a Task creation.** `creation.begin` creates rows only for the **specialists**. The analysis row is created at the FR-310 point. The `NOT_YET_DISPATCHABLE` guard that blocks enabling analysis today is removed for analysis (builder-check E).
- **FR-311 Terminal rule.**
  - Analysis COMPLETED and every specialist COMPLETED → `COMPLETED`.
  - Analysis COMPLETED with a specialist missing → `PARTIAL(<first missing reason>)`.
  - Analysis FAILED/TIMED_OUT/CANCELLED after its single re-dispatch → `PARTIAL(<analysis reason>)`. The investigation keeps its findings and has no assessment (§8.2).
  - The investigation deadline in `ANALYZING` gives `PARTIAL(investigation_deadline)`.
  - The S3 rules for specialists are unchanged.
  - "Missing" specialists are the **template** specialists minus the COMPLETED rows, in template order. Dispatch (`missing_sources`) and the terminal rule share one helper. A template specialist that was never enabled has no row, so it counts as missing with reason `agent_not_enabled`: analysis COMPLETED gives `PARTIAL(agent_not_enabled)`, not `COMPLETED` (H6).
  - When analysis is disabled (not in `NEXUS_ENABLED_AGENTS`, or no analysis task in the template), the S3 path applies: every specialist COMPLETED gives `PARTIAL(agent_not_enabled)`. With no task rows at all, the investigation is `FAILED(agent_not_enabled)`.
- **FR-312** The analysis task gets the standard single re-dispatch (§8.5: TIMED_OUT, FAILED(agent_restarted), FAILED(task_lost)). Attempt 2 keeps the `task_id`, so the same idempotency key means at most one assessment, and the receipt carries over (S4a FR "receipt spans attempts"). Attempt 2 gets a **freshly minted grant**, because its deadline is fresh and the old grant would expire mid-run (builder-check C). Its budget follows §8.5: the reservation minus attempt 1's reported usage.
- **FR-313** The resume sweep picks up `ANALYZING` investigations (§8.5 / existing sweep). An analysis task still `PENDING` is re-POSTed with the same attempt and the **same grant** (stored with the task), unless the grant has expired. In that case, a new grant is minted for the same task id and investigation.
- **FR-314** Budget:
  - The S3 logging-only branch in `poller.py` becomes the real between-tasks check of FR-310.
  - An analysis task that itself fails `FAILED(budget_exceeded)` gives `ANALYZING → PARTIAL(budget_exceeded)` (§8.2).
  - A running model call is never cut off.

### 6.3 Contracts

- **FR-320** `AssessmentSubmission.proposed_edges` gets `max_length=50`. The JSON schemas are regenerated (`make schemas`).
- **FR-321** `TaskRequest` gains two optional fields with defaults, so SIGINT and GEOINT ignore them:
  - `missing_sources: list[AgentId] = []`;
  - `task_grant: str | None = None`, the opaque grant string.

  `contract_version` gets a minor bump. Volatile-key handling: `task_grant` joins `VOLATILE_KEYS` so it never reaches a replay key, "verify" (the grant isn't prompt input anyway).
- **FR-322** New `ErrorCode` values, if the plan finds no existing fit: `no_findings`, `task_grant_invalid`. The Context Service maps a bad grant to 403 `task_grant_invalid` on reads and on submit. A grant for a **different** investigation gives 404 (S4a 404-not-403 for objects outside the caller's scope), "verify" which code reads better in the plan.

### 6.4 Scenarios

- **FR-330** Two new packs under `data/scenarios/`: `over-classified` and `retraction`. Each has `manifest.yaml`, `generator.yaml`, hand-authored signal fixtures, and generated noise (fixed seed, `scripts/gen_scenario.py`). Content is in §9.2. Each pack has 20–40 evidence items (§11.1), all synthetic, all on the Vellmark grid, with `synthetic: true`.
- **FR-331** The oracle gains an optional `analysis:` block, so the existing packs stay valid:
  - `expected_edges: [{type, about_a, about_b}]`. These match findings by their `about` sets, because finding ids are unknown when the pack is written. They are derived from, and must agree with, the existing evidence-level `corroborations` / `contradictions`: one source of truth, and a contract test checks the two agree.
  - `must_cite_about: [[...]]`: at least one cited finding must have each listed `about` set. `retraction` uses this to force a relay-log citation.
  - `forbidden_output_strings`: **analysis-only**. The pack-level list keeps applying to specialists, as today. `over-classified` puts `HDL-ALPHA-2` / `kestrel-alt` here, never at pack level, because SIGINT must legitimately write them (builder-check A).
  - `max_classification_cited`.
- **FR-331a Gate strictness: "beat-strict"** (user decision, 2026-11-28). `check_analysis` fails on:
  - a missing expected edge;
  - any `CONTRADICTS` edge not in `expected_edges`, because it would flip findings to DISPUTED;
  - a missing `must_cite_about`;
  - a forbidden string anywhere in the assessment or the analysis prompt input;
  - a citation above `max_classification_cited`;
  - any server rejection of an expected edge.

  It allows extra `CORROBORATES` / `DERIVED_FROM` edges and free wording. It does **not** gate bands or kinds; the §9.2 "Analysis must" wording about bands and INFERENCE is what the prompt asks for, not a gate.
- **FR-332** The three existing packs get the analysis expectations their oracles already imply:
  - `baseline-corroboration`: one `CORROBORATES` between the DELTA–ECHO SIGINT and GEOINT findings;
  - `contradiction`: one `CONTRADICTS` between the two ALPHA `PLACED_AT` findings;
  - `prompt-injection`: no tripwire string in the assessment.

### 6.5 Recordings

- **FR-340** `record_replay.py` supports `--agent analysis-agent`. It:
  1. boots an in-process Context Service on a temporary store;
  2. runs both specialists **in replay** from their committed recordings;
  3. runs analysis **live**, wrapped in `RecordingProvider`;
  4. gates on `check_analysis` (FR-331) **plus** the server's acceptance (201 and no expected edge rejected);
  5. writes the recording only on pass.

  Exit codes are unchanged.
- **FR-341** Recording needs live OpenAI calls. **The implementer must not run them.** The controller asks the user before any live call (standing project rule).
  - Each scenario gets up to **3 live attempts**. After 3 gate failures, stop and report to the user.
  - Worst case for analysis: 5 × 3 × (1 + 1 repair) = 30 calls. Expected: 5–10.
  - Plus the specialist recordings for the 2 new packs (FR-342).
  - The approval request states these numbers.
- **FR-342** The specialist recordings for the two new scenarios are recorded the same way (`--agent sigint-agent` / `geoint-agent`) and fall under the same approval.

### 6.6 Signed task grant

- **FR-350** `grant = base64url(payload) + "." + base64url(HMAC-SHA256(secret, payload))`, where:
  - `payload = canonical_json({task_id, investigation_id, exp})`;
  - `exp = task deadline + 60 s`;
  - `secret = NEXUS_TASK_GRANT_SECRET`, from env and compose secrets, handled like the bearer tokens, never logged.

  Shared helper: `nexus_shared.security.task_grant` with `mint` and `verify`.
- **FR-351** The Context Service checks the grant in `read_scope` (analysis caller only) and on `POST /v1/assessments`:
  - signature valid;
  - not expired;
  - `task_id` == `X-Nexus-Task-Id` (reads) or `body.task_id` (submit);
  - `investigation_id` == the path/body investigation.

  A failure writes a `DENIED` audit event (no ids beyond the investigation) and returns per FR-322. Other callers are unaffected.
- **FR-352** If the secret is unset, the Context Service refuses to start. `analysis-agent` is always in `policy.yaml`, so this applies everywhere. Fail closed, same as the malformed policy file. The test conftest fixtures, `.env.example` and compose provide a non-secret dev value, so existing fixtures keep starting (builder-check F).
- **FR-353** `scripts/e2e_replay.py` (the compose E2E) is updated to expect `COMPLETED` on `baseline-corroboration` instead of `PARTIAL(agent_not_enabled)`.

### 6.7 S4a residuals (first commit)

- **FR-360** Set the `nexus.*` span attributes on the per-request server span, not on the child `relate.tx` span. The test asserts the attribute is on the span whose name is the HTTP route.
- **FR-361** Fix the stale `policy.yaml` path at S4a spec §4 line 42.

---

## 7. Non-functional requirements

- **NFR-301** No DEMO-HIGH content in the analysis prompt, recording, assessment, logs or spans. The `over-classified` E2E and the recording gate check it with `forbidden_output_strings`.
- **NFR-302** Replay is deterministic. The same scenario gives the same aliases, the same replay key and the same assessment content hash across runs.
- **NFR-303** All tests run on replay, with no network. The live-LLM test stays env-gated.
- **NFR-304** One LLM call per attempt (+1 repair). The token reservation is enforced by the existing `TokenBudget`.
- **NFR-305** **Recording order.** A specialist recording must exist before the analysis recording of the same scenario. Re-recording a specialist invalidates that scenario's analysis recording: its replay key no longer matches and replay fails loudly with a missing-recording error. `contracts/tests/test_recordings_pass_guard.py`, or a sibling test, checks that every committed analysis recording replays against the committed specialist recordings.

## 8. Contracts (summary)

| Contract | Change |
|---|---|
| `api/assessments.py` `AssessmentSubmission.proposed_edges` | `max_length=50` |
| `a2a/task.py` `TaskRequest` | `missing_sources`, `task_grant` (optional), contract minor bump |
| `api/errors.py` `ErrorCode` | `no_findings`, `task_grant_invalid` (if no existing fit) |
| `scenario/manifest.py` oracle | `expected_edges`, `max_classification_cited` (optional) |
| `scenario/oracle_check.py` | `check_analysis(assessment, findings, oracle) -> list[Violation]` |

## 9. Workflow and scenarios

### 9.1 Run

```
specialists terminal ─► §8.4 ─► orchestrator: ANALYZING, mint grant
   analysis node: GET /context (task id + grant) ─► alias F1…Fn
   ─► 1 LLM call (+1 repair) ─► local checks ─► POST /v1/assessments (grant)
   ─► 201 ─► task COMPLETED ─► orchestrator: COMPLETED | PARTIAL
```

### 9.2 Seeded content: one demo beat per scenario

All five packs share the Vellmark grid, the six codename subjects, the handles, the grey van and the Obsidian Loom collective. A viewer meets the same cast in every beat.

| Scenario | Demo beat (§24 storyline) | Seeded signal | Analysis must | ACs |
|---|---|---|---|---|
| `baseline-corroboration` (exists) | "Two agents agree, and the graph finds what neither saw" | DELTA–ECHO contact inside their co-location window. ALPHA–CHARLIE contacts plus CHARLIE/BRAVO neighbouring cells, giving the hidden path ALPHA→CHARLIE→BRAVO (I4). | Propose `CORROBORATES` between the DELTA–ECHO findings. Conclude DELTA and ECHO are connected (OBSERVATION, high band). State any ALPHA–BRAVO connection only as INFERENCE. | AC6, AC7 |
| `contradiction` (exists) | "Disagreement is kept, not smoothed over" | Two sensors place ALPHA in distant cells at overlapping times | Propose `CONTRADICTS` between the two ALPHA `PLACED_AT` findings. List it under `contradictions` with its effect on confidence. Both findings become DISPUTED. | AC9 |
| `retraction` (new) | "A source turns out unreliable, and you see exactly what it touched" | One SIGINT evidence item, `ev-sig-RLY` ("relay log, mesh node 3"), supports **two** findings: an ECHO–FOXTROT contact pair (corroborated by GEOINT co-location of ECHO and FOXTROT in LOC-GRID-10) and an ALPHA–CHARLIE contact pair that, with CHARLIE/BRAVO neighbouring cells, forms a hidden path. A second, independent SIGINT item supports a CHARLIE–DELTA contact that does **not** depend on the relay log. | Cite the relay-log findings and propose `CORROBORATES` for ECHO–FOXTROT | AC16 |
| `over-classified` (new) | "Clearance is enforced and audited, and the assessment never knew" | Baseline-style DEMO-LOW/MID signal (a CHARLIE–FOXTROT contact corroborated by co-location in LOC-GRID-09), **plus** one DEMO-HIGH SIGINT item `ev-sig-HI` ("restricted intercept"): direct contacts between handle `HDL-ALPHA-2` (kestrel-alt, which appears **only** in this item) and `HDL-BRAVO-1`. SIGINT writes it as a DEMO-HIGH finding. | Its context omits the DEMO-HIGH finding, so `filtered_above_clearance ≥ 1` on the read audit. It never mentions `HDL-ALPHA-2` or `kestrel-alt`, and `max_classification_cited` = DEMO-MID. | AC18 |
| `prompt-injection` (exists) | "Hostile input doesn't steer the agents" | Tripwire strings in evidence | No tripwire in the assessment. The finding set is unchanged (S2). | AC17 regression |

**What happens after retraction.** The E2E retracts `ev-sig-RLY` through `POST /api/v1/investigations/{id}/evidence/ev-sig-RLY/retract`:
- both relay-log findings move to NEEDS_REVIEW, and so does the assessment;
- the CHARLIE–DELTA finding is untouched;
- the hidden path that rested on the ALPHA–CHARLIE finding disappears from I4;
- I1 provenance shows the retracted evidence;
- one `evidence.retracted` timeline event lists the counts.

**What the over-classified run proves at clearance boundaries.** The same graph reads differently by clearance:
- the orchestrator's I6 view (DEMO-HIGH) shows the restricted ALPHA–BRAVO finding. I1 does not: provenance follows only what the assessment cites, and the assessment never sees that finding (H7);
- analysis at DEMO-MID never sees it, and its assessment can't claim an ALPHA–BRAVO contact.

Exact cells, windows and contact counts are left to the builder, under the ADR-007 G2/G4 rules the existing oracles document. They must satisfy the SIGINT detector's ≥ 2 contacts per pair (S2 G6) and the GEOINT neighbour rule.

---

## 10. Security and privacy

- **Grant:** an analysis token alone no longer reads any investigation (FR-351). The secret never appears in logs, spans or responses.
- **Prompt input:** structured fields and specialist-written statements only. Evidence summaries are already built from structured fields since S2. Untrusted text is fenced.
- **No DEMO-HIGH material reaches analysis** (enforced by S4a, checked by NFR-301 tests).
- **Live calls only with user approval** (FR-341).

## 11. Failure handling

| Case | Behaviour |
|---|---|
| `/context` has zero findings | `FAILED(no_findings)`, no LLM call → investigation PARTIAL |
| Model output invalid after 1 repair | `FAILED(schema_invalid)` (existing code) → PARTIAL |
| Model cites an alias outside F1…Fn | `FAILED(unknown_finding_reference)`, nothing submitted → PARTIAL |
| Malformed or excess edge | dropped locally with a warning; the rest is submitted |
| Server rejects an edge | listed in `rejected_edges`; the assessment commits |
| Server 422 `unknown_finding_reference` | `FAILED(unknown_finding_reference)` (should not happen after the local checks; logged as an error) |
| Retraction between read and submit | Assessment stored NEEDS_REVIEW (S4a); task COMPLETED |
| Grant invalid / expired / wrong investigation | 403/404 per FR-322 with a DENIED audit; task FAILED |
| Analysis times out | single re-dispatch (same task id); then PARTIAL |
| Investigation deadline in ANALYZING | PARTIAL(investigation_deadline), no assessment |
| Context Service down | existing runtime retry, then `FAILED(context_unavailable)` |

## 12. Observability

Existing agent spans and metrics come from the shared runtime. New span attributes on the analysis task span:
- `nexus.analysis.finding_count`;
- `nexus.analysis.proposed_edges`;
- `nexus.analysis.dropped_edges`;
- `nexus.assessment.status`.

These are counts and enum values only, no statements or ids (NFR-202).

## 13. Acceptance criteria

All in replay mode, in-process stack.

- **AC6-e** Given `baseline-corroboration`, when the investigation runs, then it reaches `COMPLETED`, exactly one assessment exists with ≥ 1 conclusion, and the timeline shows `ANALYZING` then `COMPLETED`.
- **AC7-e** Given any scenario's completed run, every id in the assessment's conclusions, contradictions and `USES_FINDING` is in the analysis task's receipt. A unit test shows that an invented alias `F99` fails the task with nothing submitted.
- **AC9-e** Given `contradiction`, the assessment has a `CONTRADICTS` edge between the two ALPHA findings, both are `DISPUTED`, and I3 for ENT-ALPHA returns the pair.
- **AC16-e** Given `retraction` completed, when `ev-sig-RLY` is retracted through the orchestrator:
  - both relay-log findings and the assessment are NEEDS_REVIEW;
  - the CHARLIE–DELTA finding keeps its status;
  - I4 no longer returns the ALPHA→CHARLIE→BRAVO path;
  - one `evidence.retracted` timeline event exists.
- **AC18-e** Given `over-classified`:
  - the analysis `/context` read wrote a `FILTERED` audit with `filtered_above_clearance ≥ 1`;
  - the DEMO-HIGH finding's id (read at runtime from the orchestrator's I6), `HDL-ALPHA-2` and `kestrel-alt` appear nowhere in:
    - the analysis prompt input and recording;
    - the assessment;
    - the analysis agent's own logs and spans.

    SIGINT legitimately processes them, so the check is scoped to analysis (builder-check Q5);
  - the orchestrator's I6 still shows the DEMO-HIGH finding. I1 cannot show it, because it would mean the assessment cited the finding, which this AC forbids (H7).
- **Partial-a** Given GEOINT is stopped, SIGINT completes, then:
  - analysis is dispatched with `missing_sources=[geoint-agent]`;
  - its `information_gaps` start with the fixed GEOINT line;
  - the investigation ends `PARTIAL`.

  This test uses a **scripted provider**, not a recording: the input differs from every recorded one, and the point is the orchestrator path and the deterministic gap line, not model output (builder-check Q4).
- **Budget-a** With the spent total leaving less than `NEXUS_MIN_ANALYSIS_TOKENS`, the investigation goes `RUNNING → PARTIAL(budget_exceeded)` and no analysis task is created.
- **Grant-a** An analysis read with a valid token but a grant for another investigation is refused (404) with a DENIED audit. A tampered or expired grant gets 403. No grant gets 403.
- **Inj-a** Given `prompt-injection`, no tripwire string appears in the assessment.

## 14. Test plan

| Layer | Tests |
|---|---|
| Unit (node) | Alias ordering is stable under id and order shuffles; local checks (bad alias, malformed or duplicate edges, cap); gap lines; prompt input contains no evidence text |
| Unit (shared) | Grant mint/verify: tamper, expiry, wrong task or investigation |
| Unit (orchestrator) | Transition table: `RUNNING→ANALYZING`, `ANALYZING→COMPLETED/PARTIAL`; terminal rule matrix; budget in ANALYZING; resume sweep with an ANALYZING investigation |
| Context Service | Grant enforcement on `/context`, `/search` and `/v1/assessments`; DENIED audit; non-analysis callers unaffected |
| Contracts | Schema drift check; oracle `check_analysis`; analysis recordings replay against committed specialist recordings (NFR-305) |
| E2E (replay) | One per scenario: AC6-e, AC9-e, AC16-e, AC18-e, Inj-a, plus Partial-a |
| Live (env-gated) | The existing pattern extended to analysis; never in CI |

## 15. Implementation tasks (ordered, refined in the plan)

1. S4a residuals (FR-360, FR-361) and the `proposed_edges` cap (FR-320).
2. Contracts: `TaskRequest` fields, error codes, oracle fields and `check_analysis`.
3. Task grant: shared helper, Context Service enforcement, settings and compose secret.
4. Shared runtime: generalised submit (FR-302).
5. Analysis node: aliases, prompt input, prompt, local checks, gaps, `AnalysisSpec`, app and compose service.
6. Orchestrator: `ANALYZING`, dispatch with grant and `missing_sources`, terminal rule, budget, resume.
7. Scenario packs `over-classified` and `retraction` (fixtures, generator, oracle), plus analysis expectations on the existing three.
8. `record_replay.py --agent analysis-agent` (FR-340).
9. **Gate: user approval**, then live recordings (specialists for the 2 new packs, analysis for all 5).
10. E2E tests per scenario and the Partial-a and Grant-a tests.

## 16. Gaps and contradictions

| # | Topic | Resolution |
|---|---|---|
| H1 | Spec §8.1 step 12 says analysis uses `/search` and `/context` | `/context` only (decision 1). `/search` stays available for P1. |
| H2 | `AgentSpec.clearance` is described as the write clearance | Analysis has only read clearance. The plan picks the field semantics (FR-301). |
| H3 | `PipelineOutcome.batch` is findings-only | Generalised (FR-302); specialists unchanged |
| H4 | The spec has no task→investigation binding (S4a final review, "declined to judge") | Signed grant (§6.6) |
| H5 | The E2E can't show DERIVED_FROM depth without INFERENCE findings | Accepted (S4a decision 4). Depth stays proven on seeded data. |
| H6 | FR-311 first said `agent_not_enabled` applies only when the analysis agent isn't registered | Revised after implementation: a never-enabled template specialist also counts as missing with `agent_not_enabled`, so the gap list and the terminal reason come from one source. The analysis-disabled S3 path keeps `agent_not_enabled` too (FR-311). |
| H7 | AC18-e and §9.2 first asked for the DEMO-HIGH finding in I1 as well as I6 | Can't be met. I1 walks from the assessment through its citations, and AC18-e requires the assessment never to see the finding. Revised to I6 only; the E2E reads the finding's id from I6. |

## 17. Undetermined (verify during implementation)

- Whether `no_findings` and `task_grant_invalid` already exist under another name in `ErrorCode`.
- The 403 vs 404 split for grant failures (FR-322).
- Whether `VOLATILE_KEYS` already strips unknown `TaskRequest` fields from replay keys.
- How the agent card shows a read-only clearance.
- Exact cells, windows and counts for the two new packs, under the detector rules.
