import { describe, expect, it } from "vitest";
import { type CaseEvent, type RunState, applyEvent, emptyRun, hoursByBucket } from "./events";

const at = "2026-12-23T10:00:00Z";
let seq = 0;
const event = (type: CaseEvent["type"], payload: object) =>
  ({ seq: ++seq, type, payload, at }) as CaseEvent;
const play = (events: CaseEvent[], from: RunState = emptyRun) => events.reduce(applyEvent, from);

const started = event("run.started", { steps: [], mode: "test" });
const matched = event("step.done", {
  step: "match_work",
  entries: [
    { id: "T1", hours: "10", item_ids: ["A"], worked_in_us: false },
    { id: "T2", hours: "6", item_ids: ["A", "B"], worked_in_us: false },
    { id: "T3", hours: "4", item_ids: ["C"], worked_in_us: true },
  ],
  items: [
    { id: "A", title: "First", kind: "pr" },
    { id: "B", title: "Second", kind: "pr" },
  ],
});
const done = (id: string, bucket: string) =>
  event("item.done", { item_id: id, bucket, decided_by: "agent", reason: "", cost: "0.01" });

describe("applyEvent", () => {
  it("ignores an event it has already seen", () => {
    const once = play([started, matched]);
    expect(applyEvent(once, matched)).toBe(once);
  });

  it("starts from a clean page when a run is retried", () => {
    const failed = play([
      started,
      matched,
      event("run.failed", { status: "failed", cause: "github", text: "x", next: "y" }),
    ]);
    expect(failed.phase).toBe("failed");
    const retried = applyEvent(failed, event("run.started", { steps: [], mode: "test" }));
    expect(retried.items).toEqual({});
    expect(retried.failure).toBeNull();
    expect(retried.phase).toBe("running");
  });
});

describe("hoursByBucket", () => {
  it("counts an entry only when all of its work is read", () => {
    const one = play([started, matched, done("A", "new_software")]);
    expect(hoursByBucket(one)).toEqual({ read: { new_software: 10, us_work: 4 }, total: 20 });
  });

  it("puts an entry whose work went two ways under needs review", () => {
    const both = play([started, matched, done("A", "new_software"), done("B", "maintenance")]);
    expect(hoursByBucket(both).read).toEqual({ new_software: 10, needs_review: 6, us_work: 4 });
  });
});
