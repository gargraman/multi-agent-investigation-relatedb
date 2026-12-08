// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, api } from "@/api/client";
import type { RetractionImpact } from "@/api/types";
import { RetractDialog } from "@/components/detail/retract-dialog";

vi.mock("@/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/client")>()),
  api: { retract: vi.fn() },
}));

const retract = vi.mocked(api.retract);
const IMPACT: RetractionImpact = {
  decision_id: "dec_1",
  evidence_id: "ev-sig-RLY",
  finding_ids: ["fnd_1", "fnd_2"],
  assessment_ids: ["asm_1"],
  assertion_ids: ["ast_1"],
};

beforeEach(() => {
  retract.mockReset();
});
afterEach(cleanup);

function setup(onDone = vi.fn(), disabled = false) {
  render(<RetractDialog investigationId="inv_1" evidenceId="ev-sig-RLY" onDone={onDone} disabled={disabled} />);
  return onDone;
}

async function openDialog() {
  fireEvent.click(screen.getByRole("button", { name: "Retract ev-sig-RLY" }));
  return within(await screen.findByRole("alertdialog"));
}

describe("RetractDialog", () => {
  it("shows the exact confirm copy and sends nothing until confirmed", async () => {
    setup();
    const dialog = await openDialog();
    expect(dialog.getByText("This marks the evidence unreliable for this investigation and cannot be undone.")).toBeTruthy();
    expect(retract).not.toHaveBeenCalled();
  });

  it("confirm double-click sends one request", async () => {
    let resolve!: (v: RetractionImpact) => void;
    retract.mockReturnValue(new Promise((r) => (resolve = r)));
    const onDone = setup();
    const dialog = await openDialog();
    const confirm = dialog.getByRole("button", { name: "Retract evidence" });
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    expect(retract).toHaveBeenCalledTimes(1);
    resolve(IMPACT);
    await waitFor(() => expect(onDone).toHaveBeenCalledTimes(1));
    expect(onDone).toHaveBeenCalledWith(IMPACT);
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(retract).toHaveBeenCalledTimes(1);
  });

  it("sends the trimmed optional reason, or none", async () => {
    retract.mockResolvedValue(IMPACT);
    setup();
    let dialog = await openDialog();
    fireEvent.change(dialog.getByLabelText(/reason/i), { target: { value: "  forged relay log  " } });
    fireEvent.click(dialog.getByRole("button", { name: "Retract evidence" }));
    await waitFor(() => expect(retract).toHaveBeenCalledWith("inv_1", "ev-sig-RLY", "forged relay log"));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());

    dialog = await openDialog();
    fireEvent.click(dialog.getByRole("button", { name: "Retract evidence" }));
    await waitFor(() => expect(retract).toHaveBeenLastCalledWith("inv_1", "ev-sig-RLY", undefined));
  });

  it("problem shows in dialog and nothing refreshes", async () => {
    retract.mockRejectedValue(new ApiError({ type: "about:blank", title: "Evidence is locked", status: 409, detail: "Another decision holds it." }));
    const onDone = setup();
    const dialog = await openDialog();
    fireEvent.click(dialog.getByRole("button", { name: "Retract evidence" }));
    expect(await dialog.findByText("Evidence is locked")).toBeTruthy();
    expect(dialog.getByText("Another decision holds it.")).toBeTruthy();
    expect(onDone).not.toHaveBeenCalled();
    // The dialog stays open and the operator can try again.
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    expect((dialog.getByRole("button", { name: "Retract evidence" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("cancel closes without a request", async () => {
    setup();
    const dialog = await openDialog();
    fireEvent.click(dialog.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(retract).not.toHaveBeenCalled();
  });

  it("a disabled trigger does not open the dialog", () => {
    setup(vi.fn(), true);
    const trigger = screen.getByRole("button", { name: "Retract ev-sig-RLY" }) as HTMLButtonElement;
    expect(trigger.disabled).toBe(true);
    fireEvent.click(trigger);
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });
});
