/**
 * Public API types. Wire types are re-exported from src/api/generated (derived from
 * contracts/schemas via `npm run gen:types`). Only shapes with NO JSON Schema in contracts/
 * are declared here, and each says where it comes from.
 */
export type {
  AgentId,
  ErrorCode,
  Investigation,
  InvestigationStatus,
  OrchestratorTaskState,
  TaskView,
} from "./generated/investigation";
export type { InvestigationCancelResponse } from "./generated/investigation-cancel-response";
export type { InvestigationCreateRequest } from "./generated/investigation-create-request";
export type { InvestigationPage } from "./generated/investigation-page";
export type { TimelineEvent, TimelineEventType } from "./generated/timeline-event";
export type { FieldError, ProblemDetails } from "./generated/problem-details";
export type { Assessment, Conclusion, Contradiction } from "./generated/assessment";
export type { AuditReadGroup, AuditSummary } from "./generated/audit-summary";
export type { ContradictionPair } from "./generated/contradiction-pair";
export type { Graph, GraphEdge, GraphNode, GraphNodeLabel } from "./generated/graph";
export type { HiddenLink, HiddenLinkWindow } from "./generated/hidden-link";
export type {
  ContextEvidenceRef,
  ContextFinding,
  InvestigationContext,
  LinkedToAssertion,
  PlacedAtAssertion,
} from "./generated/investigation-context";
export type { Provenance, ProvenanceEvidence, ProvenanceFinding } from "./generated/provenance";
export type { RetractEvidenceRequest } from "./generated/retract-evidence-request";
export type { RetractionImpact } from "./generated/retraction-impact";
export type { ScenarioEntity, ScenarioList, ScenarioSummary, Story, StoryStep } from "./generated/scenario-list";

import type { InvestigationStatus, OrchestratorTaskState } from "./generated/investigation";

/**
 * Timeline payloads. The JSON Schema types `payload` as a free-form object, so these mirror the
 * Pydantic models in contracts/src/nexus_contracts/events/timeline.py by hand. Treat every field
 * as untrusted and read it through the guards in timeline.ts.
 */
export interface InvestigationStatusChangedPayload {
  from_status?: InvestigationStatus | null;
  to_status: InvestigationStatus;
  reason?: string | null;
}
export interface TaskStatusChangedPayload {
  task_id: string;
  agent_id: string;
  attempt: number;
  from_state?: OrchestratorTaskState | null;
  to_state: OrchestratorTaskState;
  reason?: string | null;
}

export type HealthLevel = "OK" | "DEGRADED" | "DOWN";

/** `GET /api/v1/system/health`, normalised. No schema in contracts/ yet. */
export interface SystemHealth {
  overall: HealthLevel;
  components: { name: string; status: string; detail: string | null; llm_mode: LlmMode | null }[];
}

/** Set on agent components only; the orchestrator reports the last mode each agent declared. */
export type LlmMode = "live" | "replay";
