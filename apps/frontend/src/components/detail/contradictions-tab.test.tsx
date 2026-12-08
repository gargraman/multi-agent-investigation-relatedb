// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, api } from "@/api/client";
import type { ContextFinding, ScenarioEntity } from "@/api/types";
import { ContradictionsTab } from "@/components/detail/contradictions-tab";

vi.mock("@/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/client")>()),
  api: { contradictions: vi.fn() },
}));
const contradictions = vi.mocked(api.contradictions);

const ENTITIES: ScenarioEntity[] = [
  { id: "ENT-C", type: "HANDLE", display_name: "Subject CHARLIE" },
  { id: "ENT-D", type: "PERSON", display_name: "Subject DELTA" },
];

function finding(id: string, over: Partial<ContextFinding> = {}): ContextFinding {
  return {
    id,
    about: ["ENT-C"],
    attempt: 1,
    classification: "DEMO-LOW",
    confidence: 0.7,
    confidence_band: "MODERATE",
    created_at: "2026-11-26T10:00:00Z",
    evidence: [{ evidence_id: "ev-1", owner_node_id: "ENT-C", sha256: "a".repeat(64), status: "ACTIVE", summary: "x" }],
    kind: "OBSERVATION",
    model_id: "m",
    prompt_version: "v1",
    source_node_id: "geoint-agent",
    statement: `statement of ${id}`,
    status: "DISPUTED",
    task_id: "tsk_1",
    valid_from: "2026-11-25T14:00:00Z",
    valid_until: "2026-11-25T15:00:00Z",
    ...over,
  };
}

beforeEach(() => {
  contradictions.mockReset();
});
afterEach(cleanup);

describe("ContradictionsTab", () => {
  it("defaults the picker to the first entity with a DISPUTED finding and shows each pair side by side", async () => {
    contradictions.mockResolvedValue([{ finding_a: "fnd_1", finding_b: "fnd_2" }]);
    render(
      <ContradictionsTab
        investigationId="inv_1"
        entities={ENTITIES}
        findings={[finding("fnd_0", { about: ["ENT-D"], status: "ACTIVE" }), finding("fnd_1", { about: ["ENT-C", "ENT-D"] }), finding("fnd_2", { about: ["ENT-D"] })]}
      />,
    );
    const picker = screen.getByLabelText("Entity") as HTMLSelectElement;
    expect(picker.value).toBe("ENT-C");
    await waitFor(() => expect(contradictions).toHaveBeenCalledWith("inv_1", "ENT-C", expect.anything()));
    const pair = within(await screen.findByTestId("contradiction-pair"));
    expect(pair.getByText("statement of fnd_1")).toBeTruthy();
    expect(pair.getByText("statement of fnd_2")).toBeTruthy();
    expect(pair.getAllByText("DISPUTED")).toHaveLength(2);
    expect(pair.getAllByText(/2026-11-25 14:00 UTC to 15:00 UTC/)).toHaveLength(2);
    expect(pair.getAllByText(/Subject DELTA/).length).toBeGreaterThan(0);
  });

  it("an explicit defaultEntityId wins, and changing the picker refetches", async () => {
    contradictions.mockResolvedValue([]);
    render(<ContradictionsTab investigationId="inv_1" entities={ENTITIES} findings={[finding("fnd_1")]} defaultEntityId="ENT-D" />);
    expect((screen.getByLabelText("Entity") as HTMLSelectElement).value).toBe("ENT-D");
    await waitFor(() => expect(contradictions).toHaveBeenCalledWith("inv_1", "ENT-D", expect.anything()));
    fireEvent.change(screen.getByLabelText("Entity"), { target: { value: "ENT-C" } });
    await waitFor(() => expect(contradictions).toHaveBeenCalledWith("inv_1", "ENT-C", expect.anything()));
  });

  it("re-reads the pairs when a finding turns DISPUTED while the tab is open", async () => {
    contradictions.mockResolvedValueOnce([]).mockResolvedValue([{ finding_a: "fnd_1", finding_b: "fnd_2" }]);
    const before = [finding("fnd_1", { status: "ACTIVE" }), finding("fnd_2", { status: "ACTIVE" })];
    const { rerender } = render(<ContradictionsTab investigationId="inv_1" entities={ENTITIES} findings={before} defaultEntityId="ENT-C" />);
    expect(await screen.findByTestId("contradictions-empty")).toBeTruthy();
    expect(contradictions).toHaveBeenCalledTimes(1);

    // Analysis marks the pair mid-stream: the page's findings re-read now says DISPUTED.
    rerender(<ContradictionsTab investigationId="inv_1" entities={ENTITIES} findings={[finding("fnd_1"), finding("fnd_2")]} defaultEntityId="ENT-C" />);
    await waitFor(() => expect(contradictions).toHaveBeenCalledTimes(2));
    expect(await screen.findByTestId("contradiction-pair")).toBeTruthy();

    // A findings re-read with the same DISPUTED set does not re-read the pairs.
    rerender(<ContradictionsTab investigationId="inv_1" entities={ENTITIES} findings={[finding("fnd_1"), finding("fnd_2")]} defaultEntityId="ENT-C" />);
    await screen.findByTestId("contradiction-pair");
    expect(contradictions).toHaveBeenCalledTimes(2);
  });

  it("says so when the entity has no contradictions", async () => {
    contradictions.mockResolvedValue([]);
    render(<ContradictionsTab investigationId="inv_1" entities={ENTITIES} findings={[]} />);
    expect(await screen.findByTestId("contradictions-empty")).toBeTruthy();
  });

  it("shows a retryable problem when the read fails", async () => {
    contradictions.mockRejectedValue(new ApiError({ type: "about:blank", title: "Bad gateway", status: 502 }));
    render(<ContradictionsTab investigationId="inv_1" entities={ENTITIES} findings={[]} />);
    expect(await screen.findByText("Bad gateway")).toBeTruthy();
    expect(screen.getByRole("button", { name: /retry/i })).toBeTruthy();
  });

  it("with no entities known, explains there is nothing to pick", () => {
    render(<ContradictionsTab investigationId="inv_1" entities={[]} findings={[]} />);
    expect(screen.getByTestId("contradictions-no-entities")).toBeTruthy();
    expect(contradictions).not.toHaveBeenCalled();
  });
});
