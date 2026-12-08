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

  it("with no links and removedBy, reports the path removed by the retraction", () => {
    render(<HiddenLinkCallout links={[]} entities={ENTITIES} removedBy="ev-sig-RLY" />);
    expect(screen.getByTestId("hidden-link").textContent).toContain("Path removed by retraction of ev-sig-RLY");
  });

  it("with no links and no removedBy renders nothing", () => {
    const { container } = render(<HiddenLinkCallout links={[]} entities={ENTITIES} />);
    expect(container.firstChild).toBeNull();
  });

  it("ignores removedBy while a link still stands", () => {
    render(<HiddenLinkCallout links={[link()]} entities={ENTITIES} removedBy="ev-other" />);
    expect(screen.queryByText(/Path removed/)).toBeNull();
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
