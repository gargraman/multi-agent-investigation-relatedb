/**
 * The ONLY module that talks HTTP to the orchestrator. Same-origin, relative `/api/v1` paths
 * (nginx in Compose, Vite proxy in dev). Every error is surfaced as an ApiError carrying an
 * RFC 7807 ProblemDetails, synthesised when the server (or the network) did not send one.
 */
import type {
  Assessment,
  AuditSummary,
  ContradictionPair,
  Graph,
  HealthLevel,
  HiddenLink,
  Investigation,
  InvestigationCancelResponse,
  InvestigationCreateRequest,
  InvestigationContext,
  InvestigationPage,
  LlmMode,
  ProblemDetails,
  Provenance,
  RetractEvidenceRequest,
  RetractionImpact,
  ScenarioList,
  ScenarioSummary,
  SystemHealth,
} from "./types";

export const API_BASE = "/api/v1";

export class ApiError extends Error {
  readonly problem: ProblemDetails;
  constructor(problem: ProblemDetails) {
    super(problem.detail ?? problem.title);
    this.name = "ApiError";
    this.problem = problem;
  }
  get status(): number {
    return this.problem.status;
  }
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function str(v: unknown): string | null {
  return typeof v === "string" && v.length > 0 ? v : null;
}

function toProblem(status: number, statusText: string, body: unknown): ProblemDetails {
  if (isRecord(body) && typeof body.title === "string") {
    const errors = Array.isArray(body.errors)
      ? body.errors.filter(isRecord).map((e) => ({
          loc: Array.isArray(e.loc) ? e.loc.filter((x) => typeof x === "string" || typeof x === "number") : [],
          msg: String(e.msg ?? ""),
          type: String(e.type ?? ""),
        }))
      : null;
    return {
      type: str(body.type) ?? "about:blank",
      title: body.title,
      status: typeof body.status === "number" ? body.status : status,
      detail: str(body.detail),
      instance: str(body.instance),
      code: str(body.code),
      errors,
    };
  }
  // FastAPI's default {detail: "..."} or a proxy HTML page: keep the status honest.
  const title = statusText || `HTTP ${status}`;
  const raw = isRecord(body) && typeof body.detail === "string" ? body.detail : null;
  return { type: "about:blank", title, status, detail: raw && raw !== title ? raw : null };
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: { Accept: "application/json", ...(init?.body ? { "Content-Type": "application/json" } : {}), ...init?.headers },
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError({
      type: "about:blank",
      title: "Orchestrator unreachable",
      status: 0,
      detail: "The request did not reach the API. Check that the stack is running.",
    });
  }
  const text = await res.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = null;
    }
  }
  if (!res.ok) throw new ApiError(toProblem(res.status, res.statusText, body));
  return body as T;
}

/* ---------- health: shape not yet in contracts/, normalise defensively ---------- */

function llmMode(v: unknown): LlmMode | null {
  return v === "live" || v === "replay" ? v : null;
}

export function normalizeHealth(body: unknown): SystemHealth {
  const levels: HealthLevel[] = ["OK", "DEGRADED", "DOWN"];
  const rec = isRecord(body) ? body : {};
  const overallRaw = String(rec.overall ?? rec.status ?? "").toUpperCase();
  const overall = (levels as string[]).includes(overallRaw) ? (overallRaw as HealthLevel) : "DEGRADED";
  const rawComponents: unknown[] = Array.isArray(rec.components)
    ? rec.components
    : isRecord(rec.components)
      ? Object.entries(rec.components).map(([name, v]) => (isRecord(v) ? { name, ...v } : { name, status: v }))
      : [];
  const components = rawComponents.filter(isRecord).map((c) => ({
    name: str(c.name) ?? str(c.component) ?? str(c.id) ?? "unknown",
    status: String(c.status ?? c.state ?? "unknown"),
    detail: str(c.detail) ?? str(c.message),
    llm_mode: llmMode(c.llm_mode),
  }));
  return { overall, components };
}

/* ---------- endpoints ---------- */

export const api = {
  async scenarios(signal?: AbortSignal): Promise<ScenarioSummary[]> {
    return (await request<ScenarioList>("/scenarios", { signal })).items;
  },
  createInvestigation(body: InvestigationCreateRequest): Promise<Investigation> {
    return request<Investigation>("/investigations", { method: "POST", body: JSON.stringify(body) });
  },
  listInvestigations(signal?: AbortSignal, cursor?: string): Promise<InvestigationPage> {
    const q = cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
    return request<InvestigationPage>(`/investigations${q}`, { signal });
  },
  getInvestigation(id: string, signal?: AbortSignal): Promise<Investigation> {
    return request<Investigation>(`/investigations/${encodeURIComponent(id)}`, { signal });
  },
  /** 200 {id, status, context_closed}; 404 unknown; 409 `investigation_terminal` if already terminal. */
  cancelInvestigation(id: string): Promise<InvestigationCancelResponse> {
    return request<InvestigationCancelResponse>(`/investigations/${encodeURIComponent(id)}/cancel`, { method: "POST" });
  },
  async systemHealth(signal?: AbortSignal): Promise<SystemHealth> {
    return normalizeHealth(await request<unknown>("/system/health", { signal }));
  },
  /** Committed findings plus the assessment, read through the Context Service. */
  findings(id: string, signal?: AbortSignal): Promise<InvestigationContext> {
    return request<InvestigationContext>(`/investigations/${encodeURIComponent(id)}/findings`, { signal });
  },
  /** `null` while no assessment exists yet (404); every other failure throws ApiError. */
  async assessment(id: string, signal?: AbortSignal): Promise<Assessment | null> {
    try {
      return await request<Assessment>(`/investigations/${encodeURIComponent(id)}/assessment`, { signal });
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) return null;
      throw err;
    }
  },
  /** I1 provenance, keyed by assessment id alone. */
  provenance(assessmentId: string, signal?: AbortSignal): Promise<Provenance> {
    return request<Provenance>(`/assessments/${encodeURIComponent(assessmentId)}/provenance`, { signal });
  },
  /** I3 contradiction neighbourhood of one entity. */
  contradictions(id: string, entityId: string, signal?: AbortSignal): Promise<ContradictionPair[]> {
    return request<ContradictionPair[]>(
      `/investigations/${encodeURIComponent(id)}/entities/${encodeURIComponent(entityId)}/contradictions`,
      { signal },
    );
  },
  /** I4 cross-agent hidden links. */
  links(id: string, signal?: AbortSignal): Promise<HiddenLink[]> {
    return request<HiddenLink[]>(`/investigations/${encodeURIComponent(id)}/links`, { signal });
  },
  /** I6 knowledge-graph view. */
  graph(id: string, signal?: AbortSignal): Promise<Graph> {
    return request<Graph>(`/investigations/${encodeURIComponent(id)}/graph`, { signal });
  },
  /** Counts-only audit summary. */
  audit(id: string, signal?: AbortSignal): Promise<AuditSummary> {
    return request<AuditSummary>(`/investigations/${encodeURIComponent(id)}/audit`, { signal });
  },
  /** I2 retraction. 201 when newly retracted, 200 with the original impact set when repeated; both resolve. */
  retract(id: string, evidenceId: string, reason?: string): Promise<RetractionImpact> {
    const body: RetractEvidenceRequest | undefined = reason ? { reason } : undefined;
    return request<RetractionImpact>(
      `/investigations/${encodeURIComponent(id)}/evidence/${encodeURIComponent(evidenceId)}/retract`,
      { method: "POST", ...(body ? { body: JSON.stringify(body) } : {}) },
    );
  },
  eventsUrl(id: string): string {
    return `${API_BASE}/investigations/${encodeURIComponent(id)}/events`;
  },
};
