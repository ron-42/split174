import { useEffect, useReducer, useState } from "react";
import { toBucket } from "./format";
import type { Bucket, Failure, Mode, VerdictBucket } from "./types";

type LiveEntry = { id: string; hours: string; item_ids: string[]; worked_in_us: boolean };

type Payloads = {
  "run.started": { steps: string[]; mode: Mode };
  "step.started": { step: string };
  "step.done": {
    step: string;
    entries?: LiveEntry[];
    items?: { id: string; title: string; kind: "pr" | "time_entry" }[];
  };
  "item.started": { item_id: string; title: string };
  "item.done": {
    item_id: string;
    bucket: VerdictBucket;
    decided_by: string;
    reason: string;
    cost: string;
  };
  "item.disagreed": { item_id: string };
  "question.added": { question_id: string; text: string };
  "run.paused": { questions: number };
  "run.done": object;
  "run.failed": Failure & { status: "failed" | "interrupted" };
  "run.cancelled": object;
};

export type CaseEvent = {
  [T in keyof Payloads]: { seq: number; type: T; payload: Payloads[T]; at: string };
}[keyof Payloads];

export type LiveItem = {
  id: string;
  title: string;
  state: "waiting" | "reading" | "done";
  bucket?: Bucket;
  decidedBy?: string;
  reason?: string;
  disagreed: boolean;
};

export type RunState = {
  seq: number;
  phase: "idle" | "running" | "paused" | "done" | "failed" | "interrupted" | "cancelled";
  mode: Mode;
  step: string | null;
  items: Record<string, LiveItem>;
  entries: LiveEntry[];
  questions: number;
  cost: string;
  startedAt: string | null;
  endedAt: string | null;
  failure: Failure | null;
};

export const emptyRun: RunState = {
  seq: 0,
  phase: "idle",
  mode: "live",
  step: null,
  items: {},
  entries: [],
  questions: 0,
  cost: "0",
  startedAt: null,
  endedAt: null,
  failure: null,
};

/** The only place events change what the screen shows. Seeing an event twice changes nothing. */
export function applyEvent(state: RunState, event: CaseEvent): RunState {
  if (event.seq <= state.seq) return state;
  const next = { ...state, seq: event.seq };
  const update = (id: string, change: Partial<LiveItem>) => {
    const old = state.items[id] ?? { id, title: id, state: "waiting", disagreed: false };
    next.items = { ...state.items, [id]: { ...old, ...change } };
  };

  switch (event.type) {
    case "run.started": // a retry starts from a clean page
      return {
        ...emptyRun,
        seq: event.seq,
        phase: "running",
        mode: event.payload.mode,
        startedAt: event.at,
      };
    case "step.started":
      next.step = event.payload.step;
      return next;
    case "step.done":
      if (event.payload.entries) next.entries = event.payload.entries;
      for (const item of event.payload.items ?? []) {
        next.items = {
          ...next.items,
          [item.id]: { id: item.id, title: item.title, state: "waiting", disagreed: false },
        };
      }
      return next;
    case "item.started":
      update(event.payload.item_id, { state: "reading", title: event.payload.title });
      return next;
    case "item.disagreed":
      update(event.payload.item_id, { disagreed: true });
      return next;
    case "item.done":
      update(event.payload.item_id, {
        state: "done",
        bucket: toBucket(event.payload.bucket),
        decidedBy: event.payload.decided_by,
        reason: event.payload.reason,
      });
      next.cost = event.payload.cost;
      return next;
    case "question.added":
      next.questions = state.questions + 1;
      return next;
    case "run.paused":
      return { ...next, phase: "paused", questions: event.payload.questions, endedAt: event.at };
    case "run.done":
      return { ...next, phase: "done" };
    case "run.failed":
      return {
        ...next,
        phase: event.payload.status,
        failure: event.payload,
        endedAt: event.at,
      };
    case "run.cancelled":
      return { ...next, phase: "cancelled", endedAt: event.at };
    default:
      return next;
  }
}

/** Hours settled so far, per bucket. An entry counts once all of its work is read. */
export function hoursByBucket(state: RunState): { read: Partial<Record<Bucket, number>>; total: number } {
  const read: Partial<Record<Bucket, number>> = {};
  let total = 0;
  for (const entry of state.entries) {
    const amount = Number(entry.hours);
    total += amount;
    const buckets = new Set(entry.item_ids.map((id) => state.items[id]?.bucket));
    if (entry.worked_in_us) read.us_work = (read.us_work ?? 0) + amount;
    else if (!buckets.has(undefined)) {
      const [only] = buckets;
      const bucket = buckets.size === 1 && only ? only : "needs_review";
      read[bucket] = (read[bucket] ?? 0) + amount;
    }
  }
  return { read, total };
}

export type Connection = "connecting" | "open" | "reconnecting";

/** Follows a case. After a dropped connection it asks only for the events it hasn't seen. */
export function useCaseEvents(caseId: string, onSettled: () => void) {
  const [state, dispatch] = useReducer(applyEvent, emptyRun);
  const [connection, setConnection] = useState<Connection>("connecting");

  useEffect(() => {
    let source: EventSource;
    let timer: ReturnType<typeof setTimeout>;
    let last = 0;

    const connect = () => {
      source = new EventSource(`/api/cases/${caseId}/events?after=${last}`);
      source.onopen = () => setConnection("open");
      source.onmessage = (message) => {
        const event = JSON.parse(message.data) as CaseEvent;
        last = Math.max(last, event.seq);
        dispatch(event);
        if (/^run\.(paused|done|failed|cancelled)$/.test(event.type)) onSettled();
      };
      source.onerror = () => {
        setConnection("reconnecting");
        // The browser retries dropped connections by itself, but gives up on an error reply.
        if (source.readyState === EventSource.CLOSED) timer = setTimeout(connect, 2000);
      };
    };
    connect();
    return () => {
      clearTimeout(timer);
      source.close();
    };
  }, [caseId, onSettled]);

  return { state, connection };
}
