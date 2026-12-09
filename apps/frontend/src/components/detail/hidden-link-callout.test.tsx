// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { HiddenLink, ScenarioEntity } from "@/api/types";
import { HiddenLinkCallout } from "@/components/detail/hidden-link-callout";

afterEach(cleanup);

const ENTITIES: ScenarioEntity[] = [
  { id: "ENT-A", type: "PERSON", display_name: "Subject ALPHA" },
  { id: "ENT-C", type: "HANDLE", display_name: "Subject CHARLIE" },
  { id: "ENT-B", type: "PERSON", display_name: "Subject BRAVO" },
];

function link(over: Partial<HiddenLink> = {}): HiddenLink {
  return {
    entity_a: "ENT-A",
    via: "ENT-C",
    entity_b: "ENT-B",
    disputed: false,
    sigint_findings: ["fnd_sig_1"],
    geoint_findings: ["fnd_geo_1", "fnd_geo_2"],
    windows: [{ cell_c: "CELL-NORTH-7", cell_b: "CELL-NORTH-9", from: "2026-11-25T14:00:00Z", until: "2026-11-25T15:30:00Z" }],
    ...over,
  };
}

describe("HiddenLinkCallout", () => {
  it("renders the path with display names, both cells, the window and supporting findings", () => {
    const onOpenFinding = vi.fn();
    render(<HiddenLinkCallout links={[link()]} entities={ENTITIES} onOpenFinding={onOpenFinding} />);
    const callout = within(screen.getByTestId("hidden-link"));
    expect(callout.getByText("Subject ALPHA → Subject CHARLIE → Subject BRAVO")).toBeTruthy();
    expect(callout.getByText("CELL-NORTH-7")).toBeTruthy();
    expect(callout.getByText("CELL-NORTH-9")).toBeTruthy();
    expect(callout.getByText(/2026-11-25 14:00 UTC to 15:30 UTC/)).toBeTruthy();
    expect(callout.queryByText("DISPUTED")).toBeNull();
    fireEvent.click(callout.getByRole("button", { name: "fnd_geo_2" }));
    expect(onOpenFinding).toHaveBeenCalledWith("fnd_geo_2");
    expect(callout.getByRole("button", { name: "fnd_sig_1" })).toBeTruthy();
  });

  it("shows DISPUTED when the link is disputed", () => {
    render(<HiddenLinkCallout links={[link({ disputed: true })]} entities={ENTITIES} />);
    expect(within(screen.getByTestId("hidden-link")).getByText("DISPUTED")).toBeTruthy();
  });

  it("falls back to the entity id when it has no display name", () => {
    render(<HiddenLinkCallout links={[link({ via: "ENT-X" })]} entities={ENTITIES} />);
    expect(screen.getByText("Subject ALPHA → ENT-X → Subject BRAVO")).toBeTruthy();
  });

  it("with no links and a removed path, reports that path removed by the retraction", () => {
    render(<HiddenLinkCallout links={[]} entities={ENTITIES} removed={[{ a: "ENT-A", via: "ENT-C", b: "ENT-B", evidenceId: "ev-sig-RLY" }]} />);
    const note = screen.getByTestId("hidden-link");
    expect(note.getAttribute("data-state")).toBe("removed");
    expect(note.textContent).toContain("Subject ALPHA → Subject CHARLIE → Subject BRAVO");
    expect(note.textContent).toContain("Path removed by retraction of ev-sig-RLY");
  });

  it("with no links and nothing removed renders nothing", () => {
    const { container } = render(<HiddenLinkCallout links={[]} entities={ENTITIES} />);
    expect(container.firstChild).toBeNull();
  });

  it("FR-527: one surviving link and one removed path render both, the removed note first", () => {
    const delta: ScenarioEntity = { id: "ENT-D", type: "PERSON", display_name: "Subject DELTA" };
    render(
      <HiddenLinkCallout
        links={[link({ entity_a: "ENT-D" })]}
        entities={[...ENTITIES, delta]}
        removed={[{ a: "ENT-A", via: "ENT-C", b: "ENT-B", evidenceId: "ev-sig-RLY" }]}
      />,
    );
    const all = screen.getAllByTestId("hidden-link");
    expect(all.map((el) => el.getAttribute("data-state"))).toEqual(["removed", "active"]);
    expect(all[0]!.textContent).toContain("Subject ALPHA → Subject CHARLIE → Subject BRAVO");
    expect(all[0]!.textContent).toContain("Path removed by retraction of ev-sig-RLY");
    expect(all[1]!.textContent).toContain("Subject DELTA → Subject CHARLIE → Subject BRAVO");
    expect(all[1]!.textContent).not.toContain("Path removed");
  });

  it("each removed path gets its own note", () => {
    render(
      <HiddenLinkCallout
        links={[]}
        entities={ENTITIES}
        removed={[
          { a: "ENT-A", via: "ENT-C", b: "ENT-B", evidenceId: "ev-1" },
          { a: "ENT-B", via: "ENT-C", b: "ENT-X", evidenceId: "ev-2" },
        ]}
      />,
    );
    const notes = screen.getAllByTestId("hidden-link");
    expect(notes).toHaveLength(2);
    expect(notes[0]!.textContent).toContain("retraction of ev-1");
    expect(notes[1]!.textContent).toContain("Subject BRAVO → Subject CHARLIE → ENT-X");
    expect(notes[1]!.textContent).toContain("retraction of ev-2");
  });

  it("renders text from the data as plain text", () => {
    const s = "<b>x</b>";
    const { container } = render(
      <HiddenLinkCallout links={[link({ windows: [{ cell_c: s, cell_b: "B", from: "2026-11-25T14:00:00Z", until: "2026-11-25T15:00:00Z" }] })]} entities={ENTITIES} />,
    );
    expect(screen.getByText(s)).toBeTruthy();
    expect(container.querySelector("b")).toBeNull();
  });
});
