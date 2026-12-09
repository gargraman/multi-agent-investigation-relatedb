// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Assessment } from "@/api/types";
import { AssessmentTab } from "@/components/detail/assessment-tab";

afterEach(cleanup);

function assessment(over: Partial<Assessment> = {}): Assessment {
  return {
    assessment_id: "asm_1",
    investigation_id: "inv_1",
    status: "ACTIVE",
    summary: "Two agents place the handle at the relay.",
    max_classification_cited: "DEMO-MID",
    model_id: "gpt-demo",
    prompt_version: "analysis-v3",
    conclusions: [
      {
        statement: "The handle used the relay on both days.",
        kind: "INFERENCE",
        confidence: 0.72,
        confidence_band: "MODERATE",
        supporting_finding_ids: ["fnd_sig_1", "fnd_geo_1"],
        limitations: ["Single source per day"],
      },
    ],
    contradictions: [],
    information_gaps: ["No overhead imagery for the second day"],
    follow_up_questions: ["Who else used the relay?"],
    ...over,
  };
}

describe("AssessmentTab", () => {
  it("renders model markup literally", () => {
    const summary = "<img src=x onerror=alert(1)> **bold**";
    const { container } = render(
      <AssessmentTab
        assessment={assessment({
          summary,
          conclusions: [
            {
              statement: "<script>alert(2)</script> _under_",
              kind: "OBSERVATION",
              confidence: 0.5,
              confidence_band: "LOW",
              supporting_finding_ids: ["fnd_1"],
            },
          ],
        })}
        onOpenProvenance={() => {}}
      />,
    );
    expect(screen.getByText(summary)).toBeTruthy();
    expect(screen.getByText("<script>alert(2)</script> _under_")).toBeTruthy();
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("strong")).toBeNull();
  });

  it("no assessment shows the reason and no provenance link", () => {
    const reason = "PARTIAL: geoint-agent did not complete";
    render(<AssessmentTab assessment={null} reason={reason} onOpenProvenance={() => {}} />);
    expect(screen.getByText(reason)).toBeTruthy();
    expect(screen.getByTestId("assessment-empty")).toBeTruthy();
    expect(screen.queryAllByTestId("provenance-link")).toHaveLength(0);
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("without a reason, says the assessment is still pending", () => {
    render(<AssessmentTab assessment={null} onOpenProvenance={() => {}} />);
    expect(screen.getByTestId("assessment-pending")).toBeTruthy();
    expect(screen.queryAllByTestId("provenance-link")).toHaveLength(0);
  });

  it("shows the classification ceiling and SYNTHETIC", () => {
    render(<AssessmentTab assessment={assessment()} onOpenProvenance={() => {}} />);
    const ceiling = screen.getByTestId("classification-ceiling");
    expect(within(ceiling).getByText("DEMO-MID")).toBeTruthy();
    expect(screen.getAllByText("SYNTHETIC").length).toBeGreaterThan(0);
  });

  it("cited findings open provenance with the finding id", () => {
    const onOpen = vi.fn();
    render(<AssessmentTab assessment={assessment()} onOpenProvenance={onOpen} />);
    const links = screen.getAllByTestId("provenance-link");
    expect(links.map((l) => l.textContent)).toEqual(["fnd_sig_1", "fnd_geo_1"]);
    fireEvent.click(links[1]!);
    expect(onOpen).toHaveBeenCalledExactlyOnceWith("fnd_geo_1");
  });

  it("shows confidence band with its value, limitations, gaps and follow-ups", () => {
    render(<AssessmentTab assessment={assessment()} onOpenProvenance={() => {}} />);
    expect(screen.getByText("MODERATE")).toBeTruthy();
    expect(screen.getByText("0.72")).toBeTruthy();
    expect(screen.getByText("Single source per day")).toBeTruthy();
    expect(screen.getByText("No overhead imagery for the second day")).toBeTruthy();
    expect(screen.getByText("Who else used the relay?")).toBeTruthy();
  });

  it("shows the assessment status as a labelled badge", () => {
    render(<AssessmentTab assessment={assessment({ status: "DISPUTED" })} onOpenProvenance={() => {}} />);
    const badge = screen.getByTestId("assessment-status");
    expect(badge.getAttribute("data-status")).toBe("DISPUTED");
    expect(badge.textContent).toContain("DISPUTED");
  });

  it("lists contradictions with their cited findings as provenance links", () => {
    const onOpen = vi.fn();
    render(
      <AssessmentTab
        assessment={assessment({
          contradictions: [
            { description: "Day-2 location disagrees", effect_on_confidence: "Lowers to MODERATE", finding_ids: ["fnd_a", "fnd_b"] },
          ],
        })}
        onOpenProvenance={onOpen}
      />,
    );
    expect(screen.getByText("Day-2 location disagrees")).toBeTruthy();
    expect(screen.getByText("Lowers to MODERATE")).toBeTruthy();
    fireEvent.click(screen.getAllByTestId("provenance-link").find((l) => l.textContent === "fnd_b")!);
    expect(onOpen).toHaveBeenCalledWith("fnd_b");
  });
});
