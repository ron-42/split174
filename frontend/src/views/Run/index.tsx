import { useMutation, useQueryClient } from "@tanstack/react-query";
import { cn } from "cn";
import { useCallback, useEffect, useState } from "react";
import { Link, Navigate, useParams } from "react-router";
import { Page } from "@/components/Shell";
import { BucketName, SplitBar } from "@/components/SplitBar";
import { ErrorNote, LoadError, Reconnecting } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { call, useCase } from "@/lib/api";
import { type LiveItem, type RunState, hoursByBucket, useCaseEvents } from "@/lib/events";
import { STEP_LABEL, clock, cost, count, hours, money } from "@/lib/format";
import { BUCKETS, type CaseView } from "@/lib/types";

export function Run() {
  const id = useParams().id as string;
  const queries = useQueryClient();
  const query = useCase(id);
  const refresh = useCallback(() => {
    void queries.invalidateQueries({ queryKey: ["case", id] });
  }, [queries, id]);
  const { state, connection } = useCaseEvents(id, refresh);
  const act = useMutation({
    mutationFn: (action: "run" | "cancel") => call(`/cases/${id}/${action}`, {}),
    onSettled: refresh,
  });

  if (query.isError) {
    return (
      <Page title="Live run">
        <LoadError error={query.error} retry={() => void query.refetch()} />
      </Page>
    );
  }
  if (query.isPending) return <RunSkeleton />;

  const view = query.data;
  if (view.status === "done") return <Navigate replace to={`/c/${id}`} />;
  const active = ["queued", "running"].includes(view.status);

  return (
    <Page
      title={view.client}
      lead={
        <>
          {money(view.amount)} {view.number && `· Invoice ${view.number}`}
          {view.is_sample && " · Sample data"}
        </>
      }
      actions={
        <Actions view={view} busy={act.isPending} act={act.mutate} canCancel={active} />
      }
    >
      {act.isError && <ErrorNote title="That didn’t work">{act.error.message}</ErrorNote>}
      <StatusLine view={view} state={state} />
      {connection === "reconnecting" && active && <Reconnecting />}
      {state.failure && view.error && (
        <ErrorNote title={view.error.text}>
          {view.error.step && `It stopped while ${STEP_LABEL[view.error.step]?.toLowerCase()}. `}
          Finished checks are saved. {view.error.next}
        </ErrorNote>
      )}
      <RunPicture state={state} active={active} />
    </Page>
  );
}

function Actions({
  view,
  busy,
  act,
  canCancel,
}: {
  view: CaseView;
  busy: boolean;
  act: (action: "run" | "cancel") => void;
  canCancel: boolean;
}) {
  if (view.status === "needs_review") {
    const open = view.questions.length;
    return (
      <Button asChild variant="solid">
        <Link to={`/c/${view.id}/review`}>
          {open ? `Answer ${count(open, "question")}` : "Review the split"}
        </Link>
      </Button>
    );
  }
  if (view.status === "draft" || view.status === "failed" || view.status === "interrupted") {
    return (
      <Button variant="solid" disabled={busy} onClick={() => act("run")}>
        {view.status === "draft" ? "Start split" : "Retry"}
      </Button>
    );
  }
  if (view.status === "cancelled") {
    return (
      <Button asChild variant="solid">
        <Link to="/new">New split</Link>
      </Button>
    );
  }
  return canCancel ? (
    <Button disabled={busy} onClick={() => act("cancel")}>
      Cancel
    </Button>
  ) : null;
}

/** One sentence on what is happening right now, then time, cost and disagreements. */
function StatusLine({ view, state }: { view: CaseView; state: RunState }) {
  const [now, setNow] = useState(Date.now);
  const running = state.phase === "running";
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(timer);
  }, [running]);

  const text: Record<CaseView["status"], string> = {
    draft: "Ready to start",
    queued: view.place_in_line
      ? `Waiting in line. ${view.place_in_line === 1 ? "You’re next" : `Place ${view.place_in_line}`}`
      : "Starting…",
    running: state.step ? `${STEP_LABEL[state.step]}…` : "Starting…",
    needs_review: view.questions.length
      ? `Finished reading. ${count(view.questions.length, "question")} for you`
      : "Finished reading. Nothing to ask",
    finalizing: "Splitting every dollar…",
    done: "Approved",
    failed: "Stopped",
    interrupted: "Interrupted",
    cancelled: "Cancelled. Finished checks are kept, nothing was charged to your client",
  };
  const seconds = state.startedAt
    ? ((state.endedAt ? Date.parse(state.endedAt) : now) - Date.parse(state.startedAt)) / 1000
    : 0;
  const disagreements = Object.values(state.items).filter((item) => item.disagreed).length;

  return (
    <div className="flex flex-col gap-1">
      <p aria-live="polite" className="text-3xl font-semibold tracking-[-0.02em] text-balance">
        {text[view.status]}
      </p>
      {state.startedAt && (
        <p className="text-ink-2">
          <span className="inline-block min-w-9">{clock(seconds)}</span>
          {" · "}
          {state.mode === "test" ? "No AI cost in test mode" : `${cost(state.cost)} so far`}
          {" · "}
          {disagreements ? count(disagreements, "disagreement") : "No disagreements"}
        </p>
      )}
    </div>
  );
}

/** The bar and the list, from nothing but events. The recorded demo uses it too. */
export function RunPicture({ state, active }: { state: RunState; active: boolean }) {
  return (
    <>
      <Hours state={state} />
      <Items state={state} waiting={active} />
    </>
  );
}

function Hours({ state }: { state: RunState }) {
  const { read, total } = hoursByBucket(state);
  if (total === 0) return null;
  const done = BUCKETS.reduce((sum, bucket) => sum + (read[bucket] ?? 0), 0);
  const shown = BUCKETS.filter((bucket) => read[bucket]);
  const summary = `${done} of ${hours(total)} sorted`;
  return (
    <section aria-label="Hours sorted so far" className="flex flex-col gap-3">
      <SplitBar values={read} rest={total - done} label={summary} className="h-16 sm:h-20" />
      <div className="flex flex-wrap gap-x-6 gap-y-1">
        <span className="font-medium">{summary}</span>
        {shown.map((bucket) => (
          <span key={bucket} className="flex gap-2 text-ink-2">
            <BucketName bucket={bucket} />
            {read[bucket]}
          </span>
        ))}
      </div>
    </section>
  );
}

const ORDER = { reading: 0, done: 1, waiting: 2 };

function Items({ state, waiting }: { state: RunState; waiting: boolean }) {
  const items = Object.values(state.items).toSorted((a, b) => ORDER[a.state] - ORDER[b.state]);
  if (items.length === 0) {
    return waiting ? <Skeleton className="h-64" /> : null;
  }
  const entriesOf = (item: LiveItem) =>
    state.entries.filter((entry) => entry.item_ids.includes(item.id));
  return (
    <section aria-labelledby="work-heading">
      <h2 id="work-heading" className="mb-2 text-base font-semibold">
        Work found
      </h2>
      <ul className="border-t">
        {items.map((item) => (
          <li
            key={item.id}
            className="grid min-h-14 grid-cols-[1fr_auto] items-center gap-x-4 border-b py-2"
          >
            <div className="min-w-0">
              <p className={cn("truncate", item.state === "waiting" && "text-ink-3")}>
                {item.title}
              </p>
              <p className="truncate text-xs text-ink-3">
                {item.id.startsWith("PR-") ? item.id.replace("PR-", "#") : "No pull request"} ·{" "}
                {hours(entriesOf(item).reduce((sum, entry) => sum + Number(entry.hours), 0))}
                {item.disagreed && " · The two checks disagree"}
              </p>
            </div>
            <ItemState item={item} stopped={!waiting} />
          </li>
        ))}
      </ul>
    </section>
  );
}

function ItemState({ item, stopped }: { item: LiveItem; stopped: boolean }) {
  if (item.state === "done" && item.bucket) {
    return <BucketName bucket={item.bucket} className="animate-settle" />;
  }
  if (stopped) return <span className="text-ink-3">Not checked</span>;
  return (
    <span className={cn("text-ink-3", item.state === "reading" && "animate-breathe text-ink-2")}>
      {item.state === "reading" ? "Reading…" : "Waiting"}
    </span>
  );
}

function RunSkeleton() {
  return (
    <Page title="Live run" heading={<Skeleton className="h-7 w-48" />}>
      <Skeleton className="h-10 w-80 max-w-full" />
      <Skeleton className="h-20" />
      <Skeleton className="h-64" />
    </Page>
  );
}
