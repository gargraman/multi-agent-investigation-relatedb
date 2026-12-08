// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { TaskChip } from "@/components/task-chip";
import { badgeVariants } from "@/components/ui/badge";
import { CHIP_META, type ChipState } from "@/lib/task-state";

afterEach(cleanup);

const STATES = Object.keys(CHIP_META) as ChipState[];

describe("TaskChip", () => {
  it("renders all seven states, each with data-state, its label and an icon", () => {
    render(
      <ul>
        {STATES.map((s) => (
          <li key={s}>
            <TaskChip state={s} data-testid={`chip-${s}`} />
          </li>
        ))}
      </ul>,
    );
    const labels = new Set<string>();
    const iconMarkup = new Set<string>();
    for (const s of STATES) {
      const chip = screen.getByTestId(`chip-${s}`);
      expect(chip.getAttribute("data-state")).toBe(s);
      expect(chip.textContent).toBe(CHIP_META[s].label);
      const svg = chip.querySelector("svg");
      expect(svg).not.toBeNull();
      expect(svg!.getAttribute("aria-hidden")).toBe("true");
      labels.add(chip.textContent ?? "");
      iconMarkup.add(svg!.innerHTML);
    }
    expect(labels.size).toBe(7);
    expect(iconMarkup.size).toBe(7);
  });

  it("maps each state's tone to a distinct Badge class set", () => {
    const classes = STATES.map((s) => badgeVariants({ tone: CHIP_META[s].tone }));
    expect(new Set(classes).size).toBe(7);
  });
});
