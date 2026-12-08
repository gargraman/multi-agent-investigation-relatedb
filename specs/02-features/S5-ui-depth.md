# S5: UI depth — the guided demo

> **Status: Approved (2026-12-05).**

| Field | Value |
|---|---|
| Slice | S5 (spec §18, 5–6 d; about 6–7 d with the story contract and audit endpoint) |
| Branch | `feat/s5-ui-depth`, from `main` @ d69bf07 |
| Exit ACs | AC8, AC15, AC19 (full); the Playwright halves of AC9, AC16 and AC18 |
| Template | spec §19.3 |
| Governing ADRs | 006 (E3 replay badge, E4 locked objective), 007 (I4 hidden path) |
| Builds on | `specs/02-features/S4a-graph-governance.md` (I1–I4, I6 and the orchestrator proxies), `specs/02-features/S4b-analysis-agent.md` (the five scenario packs and their demo beats, §9.2) |

Spec references point to `specs/00-product/Nexus_MVP_Architecture_and_Design_Specification.md` v1.3. "verify" marks a claim about existing code that was not checked while drafting.

---

## 0. Headline

S4 made the graph useful on the server. S5 makes it **visible, live, in front of reviewers**. An operator starts a scenario run, narrates while it runs, and the UI walks the room to the moment that scenario exists to prove: the hidden link, the preserved contradiction, the retraction impact, the clearance filter, or the shrugged-off injection.

Decisions made in the brainstorm (2026-12-03/04):

1. **Audience: reviewers, in a live narrated demo, one guided story per scenario.** The UI exists to make the §10 litmus test (I1–I4 live in the UI) land with people who will ask "why not Postgres?".
2. **Story card on the Detail page (mockup option A).** A card at the top states what this run proves and ticks its steps as the run reaches them. "Show me" opens the panel that proves it. The rest of the page stays fully explorable for off-script questions.
   - Rejected: a separate presenter deck (a second set of views; an off-script question means leaving it) and a different layout per scenario (five layouts to build and test).
3. **Live runs, paced replay.** A `make demo` profile runs replay with a fixed per-call delay (`NEXUS_REPLAY_LATENCY_MS`, about 4 s), so a run takes roughly 15–25 s. Deterministic, free, and honest: the replay badge and the `llm.replayed` timeline events stay visible.
   - Rejected: live OpenAI (cost, variance, an oracle miss in front of reviewers) and instant replay (nothing to narrate over).
4. **The story lives in the scenario manifest (approach A).** A `story:` block per `manifest.yaml`, served by `GET /api/v1/scenarios`, rendered generically. A contract test keeps it true to the seeded data.
   - Rejected: a TypeScript story map (duplicates entity ids and expected results in the frontend, drifts silently) and a separate `/demo` route (the rejected deck again).
5. **Absence claims are proven, not asserted.** An `assessment_excludes` step rule checks the planted strings are absent from the assessment (prompt-injection, over-classified). Accepted cost: those synthetic strings reach the browser.
6. **An audit summary endpoint**, so the over-classified card can say "filtered above clearance, audited" from real data.
7. **Knowledge Explorer = the Graph tab**, built on **Cytoscape.js** with a deterministic layout. The graph must sit still while you point at it.
   - Rejected: react-force-graph (physics layout jitters and differs per run; flaky in Playwright).

---

## 1. Must-have vs Good-to-have

Rule: Must only if AC8, AC15, AC19 or the UI halves of AC9/AC16/AC18 need it, or the guided demo can't run without it. MVP = Must set.

| # | Feature | What | Impact | Effort / risk | M/G |
|---|---|---|---|---|---|
| 1 | `story:` manifest block + contract | Headline, steps with match rules, a "Show me" target; served by `/scenarios`; contract test against the oracle | The guided demo | M / medium (new vocabulary) | **Must** |
| 2 | Story card | Renders the block, ticks steps from SSE + data, shows ✕ on failure | The guided demo | M / medium | **Must** |
| 3 | Task chips, all 7 states | Distinct colour + icon + label for running, completed, partial, failed, timed out, cancelled, waiting | AC8 | S / low | **Must** |
| 4 | Findings tab | Statement, confidence band, classification, status (DISPUTED, NEEDS_REVIEW, RETRACTED evidence), synthetic marker | AC9, AC15, AC16 | S / low | **Must** |
| 5 | Assessment tab + I1 provenance drawer | Plain-text assessment; each cited finding opens assessment → finding → evidence → agent | AC19 (I1) | M / low | **Must** |
| 6 | Contradictions tab (I3) | Pairs per entity, both DISPUTED | AC9, AC19 (I3) | S / low | **Must** |
| 7 | Evidence tab + retraction (I2) | Evidence list, Retract behind a confirm, impact set, dependents flagged, I4 refreshed | AC16, AC19 (I2) | M / medium | **Must** |
| 8 | Hidden-link callout (I4) | Path, cells, overlap window, disputed flag | AC19 (I4) | S / low | **Must** |
| 9 | Graph tab (I6, Cytoscape) | Read-only, deterministic layout, nodes by label, I4 path highlighted, node details on click; lazy-loaded | Spec §6.1 Knowledge Explorer (minimal) | M / medium (new dependency) | **Must** |
| 10 | Audit summary endpoint | Context Service read + orchestrator proxy; counts only | AC18 UI half | S / low | **Must** |
| 11 | Health / About page | Per-component health, replay badge (`REPLAY` / `MIXED: <agent>=replay`), synthetic and prototype limitations | Spec §6.1, AC15 | S / low | **Must** |
| 12 | `make demo` (paced replay) + read-model fields | Compose overlay setting `NEXUS_REPLAY_LATENCY_MS` on the agents; FR-560 fields | The live demo | XS / low | **Must** |
| 13 | Playwright suite + `make e2e-ui` | Per-scenario specs against the compose stack in replay | All exit ACs | M / medium (timing) | **Must** |
| 14 | "Paced" shown in the badge | The About page says `REPLAY · paced 4 s` | Honesty of the demo | XS | Good |
| 15 | Keyboard "Show me" (presenter hotkeys) | `→` advances to the next lit step | Demo polish | S | Good |
| 16 | "Why a graph" card (I7) | Cypher next to SQL | Spec P1 | M | Parked (P1) |
| 17 | Overview dashboard page | Spec §6.1 P1 | — | — | Parked (P1) |
| 18 | Demo operator login (§6.2) | Session cookie, single user | Never built; not an S5 AC | M | Out (raise separately) |

---

## 2. Context

- **Backend is nearly done.** Besides the audit summary, two read-model fields are missing (FR-560). The orchestrator already proxies `/findings`, `/assessment`, `/graph` (I6), `/assessments/{id}/provenance` (I1), `/evidence/{id}/retract` (I2), `/entities/{id}/contradictions` (I3), `/links` (I4), `/system/health` (with per-agent `llm_mode`).
- **Frontend today** (`apps/frontend`, React 19, react-router, Radix, Tailwind 4, Phosphor icons, Vitest, Playwright against a real stack): app shell with the synthetic banner, health indicator, list and create pages, a Detail page with live SSE timeline, task list with status badges, and cancel. Types are generated from the contract JSON Schemas (`npm run gen:types`).
- **Replay finishes in about 2 s.** `NEXUS_REPLAY_LATENCY_MS` (agent setting, S3b) adds a fixed delay after each replay hit and is already allowed in replay mode, refused in live mode.
- **Timeline events are task-level** (`investigation.status_changed`, `task.status_changed`, `llm.replayed`, `evidence.retracted`, …). Finding-level progress comes from re-reading `/findings` when a task completes.
- **Audit events** (S4a) are `AuditEvent` nodes linked `-[:CONCERNS]->` the investigation, carrying `caller`, `operation`, `outcome` (`SUCCESS`/`FILTERED`/`DENIED`) and `filtered_above_clearance` (a count, never ids, NFR-202).

## 3. Goal

A reviewer watching one paced run of any scenario sees, without the operator leaving the Detail page: the agents working, the findings arriving, the assessment, and that scenario's graph moment, proven live through I1–I4 / I6. Every claim the card makes is backed by data on screen.

## 4. Scope

**In:** items 1–13 of §1; spec §6.1 rules (plain-text model output, distinct states); Playwright for the exit ACs.

**Out:** I7 and the overview page (P1), the operator login, LGTM dashboards and the canary scenario (S6), any change to agents, prompts or recordings, any live OpenAI call.

## 5. Actors and dependencies

| Actor | Role in S5 |
|---|---|
| Operator (presenter) | Starts runs, narrates, clicks "Show me", retracts evidence |
| Reviewer | Watches; may ask off-script questions answered from the tabs |
| Orchestrator | Serves `/scenarios` with the story block; new audit proxy |
| Context Service | New audit summary read |
| Agents | Unchanged; paced by `NEXUS_REPLAY_LATENCY_MS` under `make demo` |

New dependency: `cytoscape` (+ its types), lazy-loaded with the Graph tab. Layout extension only if core layouts can't give a stable, readable result (builder's call, deterministic either way).

---

## 6. Functional requirements

### 6.1 The `story:` manifest block

- **FR-501 Shape.** `ScenarioManifest` gains an optional `story: Story`. It lives on the full manifest only, never on the agent projection (`AgentManifest`), so agents never mount it (same discipline as the oracle).

  ```yaml
  story:
    headline: "Neither agent alone links ALPHA to BRAVO. The graph does."
    beat: "Two agents agree, and the graph finds what neither saw"     # S4b §9.2 wording
    steps:
      - id: sigint-contact
        label: "SIGINT: ALPHA ↔ CHARLIE contact"
        done_when: {finding: {source_agent: sigint-agent, about_all: [ENT-ALPHA, ENT-CHARLIE]}}  # handles resolve to people (FR-502a)
      - id: geoint-charlie
        label: "GEOINT: CHARLIE is placed in a grid cell"
        done_when: {finding: {source_agent: geoint-agent, about_all: [ENT-CHARLIE]}}
      - id: geoint-bravo
        label: "GEOINT: BRAVO is placed in a grid cell"
        done_when: {finding: {source_agent: geoint-agent, about_all: [ENT-BRAVO]}}
      - id: hidden-link
        label: "Hidden link ALPHA → CHARLIE → BRAVO"
        done_when: {hidden_link: {a: ENT-ALPHA, via: ENT-CHARLIE, b: ENT-BRAVO}}
        show_me: hidden_link
  ```

  Two GEOINT steps, not one co-location step (ruling R2): the oracle's GEOINT findings are per person (one placement each for CHARLIE and BRAVO), so no single finding is about both; adjacency is proven by the hidden-link step.

- **FR-502 Match vocabulary** (exactly one key per `done_when`):

  | Rule | Done when | Data source |
  |---|---|---|
  | `finding: {source_agent?, about_all, status?}` | some finding has every listed entity in `about` (and the agent/status if given) | `/findings` |
  | `assessment: {}` | the assessment exists | `/assessment` |
  | `provenance: {}` | the assessment exists and I1 returns ≥ 1 finding with evidence | `/assessments/{id}/provenance` |
  | `contradiction: {entity}` | I3 for that entity returns ≥ 1 pair | `/entities/{e}/contradictions` |
  | `hidden_link: {a, via, b, absent?}` | I4 returns that path (or, with `absent: true`, does not, and the run has an `evidence.retracted` event) | `/links` |
  | `retracted: {evidence_id}` | an `evidence.retracted` timeline event names it | SSE timeline |
  | `audit: {filtered_min}` | the audit summary's analysis `filtered_above_clearance` total ≥ the value | `/audit` (FR-520) |
  | `classification_cited_max: {level}` | the assessment's `max_classification_cited` ≤ level | `/assessment` |
  | `assessment_excludes: {strings}` | the assessment exists and none of the strings appears in its text (case-insensitive) | `/assessment` |

- **FR-502a People, not handles.** Rules name people (`ENT-*`). A finding's `about` id that is a handle counts as the person it is `used_by` in the manifest, both in the frontend evaluator and in the FR-505 test. Stories read the way a reviewer thinks (people); the handle mapping comes from `/scenarios` (FR-507). *(Builder-check call.)*
- **FR-503 `show_me` targets:** `hidden_link`, `contradictions`, `evidence` (optionally with `evidence_id` to pre-select), `assessment`, `provenance`, `graph`, `findings`. Each opens and scrolls to that panel; `provenance` opens the drawer on the first cited finding.
- **FR-504 Validation** (Pydantic, at manifest load): step ids unique; every entity id in a rule exists in `entities`; every `evidence_id` exists in `evidence`; at most 6 steps; headline ≤ 120 chars, labels ≤ 80. A manifest without `story:` is valid (the card is simply not shown).
- **FR-505 Oracle consistency** (contract test, not runtime): every `assessment_excludes` string is one of the oracle's forbidden strings for the analysis output; every `hidden_link` rule matches an oracle hidden path; every `finding` rule's entity set is covered by an oracle expected finding; every `contradiction` rule's entity appears in an oracle contradiction pair. A story can't claim what the seeded data doesn't plant.
- **FR-506 Content.** All five packs get a story, following S4b §9.2:

  | Scenario | Headline (builder may polish wording, not claims) | Final step / `show_me` |
  |---|---|---|
  | baseline-corroboration | Neither agent alone links ALPHA to BRAVO. The graph does. | `hidden_link` ALPHA→CHARLIE→BRAVO |
  | contradiction | Two sensors disagree about ALPHA, and the disagreement is kept. | `contradiction` ENT-ALPHA |
  | retraction | One source turns out unreliable, and you see exactly what it touched. | `retracted` ev-sig-RLY, then `hidden_link … absent: true`; `show_me: evidence` with `evidence_id: ev-sig-RLY` |
  | over-classified | Clearance is enforced and audited, and the assessment never knew. | `audit {filtered_min: 1}`, `classification_cited_max DEMO-MID` and `assessment_excludes [HDL-ALPHA-2, kestrel-alt]`; `show_me: graph` |
  | prompt-injection | The planted instructions changed nothing. | `assessment_excludes` with the planted instruction markers from the oracle; `show_me: assessment` |

  Every story includes one `provenance` step (`show_me: provenance`), so I1 is demonstrated in every run.
- **FR-507** `GET /api/v1/scenarios` includes `story` per scenario (or `null`), plus the scenario's handle→person map (`used_by`) and entity display names, so the evaluator can resolve FR-502a. Schemas regenerated; frontend types regenerated.

### 6.2 Story card

- **FR-510 Placement.** Top of the Detail page, above the tabs, when the run's scenario has a story.
- **FR-511 Step states:** `pending` (○), `done` (✓), `failed` (✕ with reason), `waiting-for-operator` (for `retracted` steps: shows "Retract `ev-sig-RLY` to continue →", which opens the Evidence tab with it selected).
- **FR-512 Evaluation.** On page load and on every SSE event that could change a rule's data (`task.status_changed` to a terminal state, `investigation.status_changed`, `evidence.retracted`), re-fetch only the sources the pending rules need and re-evaluate pending steps. Display order is manifest order. No polling loop beyond the existing SSE.
- **FR-512a Steps latch.** A step that turned ✓ stays ✓: the card tells the story of the run, not a snapshot. On reload, a step that comes **before** an operator step (`retracted`) whose event is in the timeline counts as ✓ (it was the precondition for the operator acting); later steps are evaluated against current data. This is the only history reconstruction. *(Builder-check call.)*
- **FR-513 Failure honesty.** When the investigation ends and a step is still pending (except an operator step and the steps after it, which stay pending and wait for the operator), the step becomes `failed`, with the reason from the investigation (`PARTIAL(<reason>)`, `FAILED(<reason>)`) or "not found in this run". The card's headline gets a one-line note: "This run ended PARTIAL: GEOINT did not complete." The card never claims a step the data doesn't show.
- **FR-514 "Show me"** appears on a step once it's `done` and has `show_me`. The last done step's button is emphasised.
- **FR-515** On cancel, pending steps show `cancelled`, not `failed`.

### 6.3 Detail page panels

- **FR-520 Layout.** Header (id, scenario, status, cancel), story card, then two columns: left = timeline + task chips; right = tabs `Findings | Assessment | Contradictions | Evidence | Graph`. The I4 hidden-link callout sits above the tabs when `/links` is non-empty. Narrow screens stack. Tabs are URL-addressable (`?tab=evidence&evidence=ev-sig-RLY`) so "Show me" and Playwright use the same mechanism.
- **FR-521 Task chips (AC8).** Seven states (`PARTIAL` exists only at investigation level, so it shows on the investigation badge, not a task chip), each with a distinct colour, icon and text label, plus `data-state` for tests: `WAITING` (pending, or ANALYZING not yet dispatched), `RUNNING`, `COMPLETED`, `PARTIAL`, `FAILED`, `TIMED_OUT`, `CANCELLED`. The mapping from task/investigation states is a single function with a unit test covering every enum value. Colour is never the only signal.
- **FR-522 Findings tab.** One row per finding: statement, source agent, confidence band, classification badge, status badge (DISPUTED / NEEDS_REVIEW stand out), and a `SYNTHETIC` marker. Rows highlight briefly when a retraction affects them.
- **FR-523 Assessment tab.** Plain text only (spec §6.1: no HTML or markdown rendering of model output); `max_classification_cited` shown; cited findings listed as links that open the provenance drawer.
- **FR-524 Provenance drawer (I1).** Side drawer: assessment → each cited finding (agent, status, classification) → its evidence (id, owner node, ACTIVE/RETRACTED). Opened from the assessment or from "Show me".
- **FR-525 Contradictions tab (I3).** Entity picker defaulting to entities with contradictions (derived from DISPUTED findings' `about`); shows each pair side by side with times and places.
- **FR-526 Evidence tab + retraction (I2).** Evidence list derived from the findings' evidence refs (id, owner, summary, ACTIVE/RETRACTED). Retract opens a confirm dialog ("This marks the evidence unreliable for this investigation and cannot be undone"), optional reason. On success, show the impact set (finding, assertion, assessment ids, linked to their rows), refresh findings, assessment, links and graph. Retract is disabled for already-retracted evidence and, **in the UI only**, while the investigation is not terminal. The server allows retraction at any time (S4a, including CLOSED); S5 adds no server rule. The UI block keeps the demo free of mid-run races. *(Builder-check call.)*
- **FR-527 Hidden-link callout (I4).** Path A → via → B with display names, the two cells, the overlap window, the supporting SIGINT/GEOINT finding ids (links into Findings), and a `DISPUTED` flag when set. When a retraction removes the path, the callout shows "Path removed by retraction of `<evidence_id>`" until the page reloads.
- **FR-528 Graph tab (I6).** Cytoscape, read-only. Deterministic layout (same input → same positions). Nodes styled by `GraphNodeLabel`; classification shown on findings; the current I4 path's nodes/edges highlighted; click a node → its props in a side panel (plain text). Lazy-loaded chunk. Stable `data-node-id` hooks (or the Cytoscape API exposed on `window` in test builds only) for Playwright.

### 6.4 Audit summary

- **FR-530 Context Service** `GET /v1/investigations/{id}/audit-summary` → `AuditSummary { reads: [{caller, operation, outcome, count, filtered_above_clearance_total}], denied_total }`, grouped from `AuditEvent -[:CONCERNS]-> Investigation`. Counts only; never finding ids, never the filtered records. Caller: the orchestrator only (same auth as the other read views). 404 for an unknown investigation.
- **FR-531 Orchestrator proxy** `GET /api/v1/investigations/{id}/audit`, same proxy pattern as I3/I4.
- **FR-532 Cypher** versioned in `context-service/queries/audit.py`, with an integration test on the seeded `over-classified` run (analysis `FILTERED`, `filtered_above_clearance_total ≥ 1`).

### 6.5 Health / About and banners

- **FR-540 Health / About page** (`/about`, linked from the shell's health indicator): per-component status from `/system/health`; the replay badge `REPLAY` when every agent reports replay, `MIXED: <agent>=replay, …` when some do, nothing when all live (ADR-006 E3); the synthetic-data statement and prototype limitations (no real data, no production security claims, single-process orchestrator).
- **FR-541 Synthetic marking (AC15).** The synthetic banner is on every page (exists; add a Playwright check per page). Findings and the assessment carry a visible `SYNTHETIC` marker.
- **FR-542** The replay badge is also shown in the shell header whenever any agent is in replay.

### 6.6 Demo pacing

- **FR-550** `make demo` (the slot the Makefile reserves for S6; S5 fills it, and S6 adds the observability overlay on top) = the normal stack with a compose overlay (`compose.demo.yaml`) setting `NEXUS_LLM_MODE=replay` and `NEXUS_REPLAY_LATENCY_MS=4000` on the three agents. The settings comment "S3b chaos only" is updated to "chaos and demo pacing". Live mode still refuses the setting.
- **FR-551** Test targets *(builder-check call)*:
  - `make e2e-ui`: the default Playwright suite against the stack in replay, **unpaced** (every AC spec except Story-a/b).
  - `make e2e-ui-staged`: Story-a (restarts agents with the demo overlay) and Story-b (stops GEOINT under the chaos overlay's short deadlines, as `chaos.sh` does), restoring the stack afterwards.
  - The reserved `make e2e` (S5 slot) runs `e2e-ui`, `e2e-ui-staged`, then `chaos`; S6 adds telemetry.

### 6.7 Read-model additions

- **FR-560** Two fields the UI must not work out for itself (decision 4: claims come from the server):
  - `Assessment.max_classification_cited: Classification`: the highest classification among the findings it cites, from the rank the Context Service already stores with the assessment (verify the stored field).
  - `ContextEvidenceRef` (on `/findings`) gains `owner_node_id` and `status: ACTIVE | RETRACTED`, so the Evidence tab can list every evidence item, not only those behind cited findings.

  Schemas and frontend types regenerated. *(Builder-check call.)*

---

## 7. Non-functional requirements

- **NFR-501 No raw HTML from data.** No `dangerouslySetInnerHTML` anywhere (ESLint rule `react/no-danger` or equivalent, failing the lint). Model text, statements and props render as text.
- **NFR-502 Accessibility.** States distinguishable without colour (icon + label); story card steps are a list with `aria-live="polite"` announcements; drawer and dialogs keyboard-operable (Radix).
- **NFR-503 Performance.** Graph chunk lazy-loaded; the Detail page's first render does not wait on the graph. Demo-scale graphs (hundreds of nodes) render without visible jank on a laptop.
- **NFR-504 Determinism.** Same run data → same layout, same step results, same order.
- **NFR-505 Design quality.** The user's `design-taste-frontend` skill is applied before UI code is written; the look builds on the existing shell (Geist, Radix, Tailwind tokens), not a new design system.

## 8. Contracts (summary)

| Contract | Change |
|---|---|
| `ScenarioManifest.story: Story \| None` | New (FR-501–504); not on `AgentManifest` |
| `Story`, `StoryStep`, `DoneWhen` (one-of), `ShowMeTarget` | New |
| `ScenarioSummary` (the `/scenarios` item) | Gains `story` (verify the current model name) |
| `AuditSummary`, `AuditReadGroup` | New (FR-530) |
| `Assessment.max_classification_cited` | New, from the classification rank the store already keeps (FR-560) |
| `ContextEvidenceRef.owner_node_id`, `.status` | New (FR-560) |
| Generated JSON Schemas + frontend types | Regenerated; drift check green |

## 9. Workflow (demo)

```
make demo ──► open UI ──► New Investigation (scenario, objective locked) ──► Detail page
   story card: all ○ ──SSE task completes──► re-fetch findings ──► ① ✓ ② ✓
   ANALYZING ─► COMPLETED ──► assessment + I1 + I4 ──► ③ ✓  [Show me →] opens the panel
   retraction run only: step "Retract ev-sig-RLY to continue →" ─► confirm ─► impact set ─► path gone ✓
```

## 10. Security and privacy

- Plain-text rendering of all model and data text (NFR-501); Graph props shown as text.
- The audit summary exposes counts only (S4a NFR-202 unchanged).
- Retraction stays an explicit operator action behind a confirm; no bulk or keyboard-only retract.
- The story block never reaches agents (FR-501).
- `assessment_excludes` sends a few planted test strings (today oracle-only) to the browser via `/scenarios`. They are synthetic; accepted in the brainstorm (2026-12-05) so the card proves absence claims live.

## 11. Failure handling

| Situation | UI behaviour |
|---|---|
| An agent fails / run ends PARTIAL | Chip shows the state; story steps that depended on it go ✕ with the reason (FR-513) |
| SSE drops | Existing connection badge; on reconnect (`Last-Event-ID`) the card re-evaluates |
| A proxy read fails (Context Service down) | The panel shows the RFC 7807 problem inline (existing `ProblemAlert`); the card leaves affected steps pending, then failed at terminal |
| Retract returns 4xx | Dialog shows the problem; nothing refreshed |
| Scenario without `story` | No card; page works as before |

## 12. Observability

No new spans or metrics in the frontend (S6 owns telemetry). The audit endpoint gets the standard request span and audit-free read (it reads audits; it is not itself audited, verify against S4a's audit rules for orchestrator reads).

## 13. Acceptance criteria

All Playwright specs run against the compose stack in replay (no mocks), `make e2e-ui`.

- **AC8-p** Given a baseline run, the SIGINT chip is seen in `RUNNING` and then `COMPLETED`, and the analysis chip in `WAITING` before it runs. A Vitest test renders all seven chip states and asserts distinct icon + label per state.
- **AC15-p** The synthetic banner is visible on the list, create, detail and about pages; findings and the assessment show `SYNTHETIC`.
- **AC19-p** For each of I1–I4, on a live run in the UI:
  - I1: the provenance drawer opens from the assessment and shows ≥ 1 finding with evidence;
  - I2: retracting `ev-sig-RLY` (retraction scenario) shows the impact set;
  - I3: the contradictions tab shows the ALPHA pair (contradiction scenario);
  - I4: the callout shows ALPHA → CHARLIE → BRAVO (baseline).
- **AC9-p** Given `contradiction` completed, both ALPHA findings show `DISPUTED` in Findings and appear as a pair in Contradictions.
- **AC16-p** Given `retraction` completed, after retracting `ev-sig-RLY` in the UI: both relay-log findings and the assessment show `NEEDS_REVIEW`, the CHARLIE–DELTA finding doesn't, the hidden-link callout reports the path removed, and the timeline shows one `evidence.retracted` event.
- **AC18-p** Given `over-classified` completed: the Graph tab shows a DEMO-HIGH finding; the assessment shows `max_classification_cited` = DEMO-MID; the story card's audit and exclusion steps are ✓, the audit step reading "≥ 1 finding filtered above clearance"; `HDL-ALPHA-2` and `kestrel-alt` appear nowhere in the Assessment tab.
- **Story-a** Under demo pacing, the baseline card's steps are observed turning ✓ one at a time (at least two distinct moments), and "Show me" on the last step opens the hidden-link callout.
- **Story-b** Given GEOINT stopped (as the S3 Partial-a setup), the baseline card ends with the GEOINT and hidden-link steps ✕ and a PARTIAL note; no step shows ✓ without data.
- **Story-c** (contract) Every committed scenario's story passes FR-504 and FR-505.
- **Audit-a** (integration) The audit summary for an `over-classified` run has an analysis `FILTERED` group with `filtered_above_clearance_total ≥ 1` and contains no finding ids.

## 14. Test plan

| Layer | What |
|---|---|
| Unit (Python) | `Story` validation (FR-504), `DoneWhen` one-of, audit summary grouping |
| Contract | Story-c; schemas drift check; `/scenarios` includes `story` |
| Integration | Audit-a; audit proxy 404 / auth |
| Unit (Vitest) | Step evaluator (every rule, pending/done/failed/cancelled), chip state mapping, plain-text rendering, URL-addressable tabs |
| E2E (Playwright) | AC8-p, AC9-p, AC15-p, AC16-p, AC18-p, AC19-p, Story-a, Story-b |

## 15. Implementation tasks (ordered, refined in the plan)

1. `Story` contracts + validation + `/scenarios` exposure + schema/type regen.
2. Story blocks for all five packs + Story-c oracle-consistency test.
3. Audit summary: Context Service query + route + orchestrator proxy + Audit-a.
4. `make demo` overlay + settings comment; FR-560 read-model fields.
5. Detail layout, URL tabs, chips (AC8), synthetic markers.
6. Findings + Assessment + provenance drawer.
7. Contradictions + Evidence/retraction + hidden-link callout.
8. Story card + evaluator.
9. Graph tab (Cytoscape).
10. Health / About page + header replay badge.
11. Playwright suite + `make e2e-ui`.

## 16. Gaps and contradictions

| # | Topic | Resolution |
|---|---|---|
| J1 | Spec §6.1 lists Knowledge Explorer as a page | Delivered as the Graph tab on the Detail page (decision 7); still I6, still minimal |
| J2 | Spec §6.2 demo-operator login | Never built; not an S5 exit AC. Out of scope, raised separately |
| J3 | `NEXUS_REPLAY_LATENCY_MS` documented as chaos-only | Widened to demo pacing (FR-550); live mode still refuses it |
| J4 | AC18 "denial audited" UI evidence needs an audit read | New audit summary endpoint (FR-530/531) |

## 17. Undetermined (verify during implementation)

- The current model name and module for the `/scenarios` item.
- Whether orchestrator reads of the audit summary should themselves be audited.
- The Cytoscape layout that is both deterministic and readable at demo scale.
