import { expect, test } from "vitest";
import { partName } from "./parts";
import type { InvoiceLine, Part, SharedView } from "./types";

const view = { items: [], entries: [] } as unknown as SharedView;
const line: InvoiceLine = { id: "L1", description: "Laptop", hours: null, rate: null, amount: "49.99" };
const part: Part = {
  id: "L1.1", line_id: "L1", entry_id: null, item_ids: [], bucket: "other", hours: null, amount: "49.99",
};

test("a fixed fee is named after its line, not called missing hours", () => {
  expect(partName(view, line, part)).toBe("Laptop");
  expect(partName(view, line, { ...part, hours: "8" })).toBe("Hours missing from the time log");
});
