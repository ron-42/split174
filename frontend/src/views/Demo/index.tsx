import { useEffect, useState } from "react";
import { InvoiceSplit } from "@/components/InvoiceSplit";
import { Page } from "@/components/Shell";
import { Empty, ErrorNote } from "@/components/States";
import { Notes, TaxEffect, writtenBy } from "@/components/TaxEffect";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError, type Recorded, useDemo } from "@/lib/api";
import { type RunState, applyEvent, emptyRun } from "@/lib/events";
import { STEP_LABEL, count, dayOf } from "@/lib/format";
import { RunPicture } from "@/views/Run";

/** The sample case, played back from a saved run at its real speed. Open to anyone. */
export function Demo() {
  const query = useDemo();
  if (query.isPending) {
    return (
      <Page title="Demo">
        <Skeleton className="h-20" />
        <Skeleton className="h-96" />
      </Page>
    );
  }
  if (query.isError) {
    const missing = query.error instanceof ApiError && query.error.status === 404;
    return (
      <Page title="Demo">
        {missing ? (
          <Empty title="No run recorded yet">Start a split with the sample instead.</Empty>
        ) : (
          <ErrorNote title="The demo couldn’t load">{query.error.message}</ErrorNote>
        )}
      </Page>
    );
  }
  return <Playback recorded={query.data} />;
}

function usePlayback(recorded: Recorded): [RunState, () => void] {
  const [state, setState] = useState(emptyRun);
  const end = recorded.events.findIndex((event) => event.type === "run.paused");
  const events = recorded.events.slice(0, end + 1);
  const skip = () => setState((now) => events.reduce(applyEvent, now));

  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      skip();
      return;
    }
    const start = Date.parse(events[0]?.at ?? "");
    const timers = events.map((event) =>
      setTimeout(() => setState((now) => applyEvent(now, event)), Date.parse(event.at) - start),
    );
    return () => timers.forEach(clearTimeout);
    // One recording, played once.
    // oxlint-disable-next-line exhaustive-deps
  }, [recorded]);
  return [state, skip];
}

function Playback({ recorded }: { recorded: Recorded }) {
  const [state, skip] = usePlayback(recorded);
  const [approved, setApproved] = useState(false);
  const { view } = recorded;
  const finished = state.phase === "paused";
  const who = recorded.mode === "test" ? "by stand-ins, without AI" : `with ${recorded.models.join(", ")}`;

  return (
    <Page
      title="Demo"
      heading={view.client}
      lead={`Recorded run, ${dayOf(recorded.at)}, ${who}. Sample data.`}
      actions={
        approved ? undefined : finished ? (
          <Button variant="solid" onClick={() => setApproved(true)}>
            See the approved split
          </Button>
        ) : (
          <Button onClick={skip}>Skip ahead</Button>
        )
      }
    >
      {approved && view.result ? (
        <>
          <InvoiceSplit view={view} />
          <TaxEffect result={view.result} />
          <Notes result={view.result} by={writtenBy(view.result, recorded.mode)} />
        </>
      ) : (
        <>
          <p aria-live="polite" className="text-3xl font-semibold tracking-[-0.02em] text-balance">
            {finished
              ? `Finished reading. The contractor answered ${count(state.questions, "question")}`
              : `${STEP_LABEL[state.step ?? "read_invoice"]}…`}
          </p>
          <RunPicture state={state} active={!finished} />
        </>
      )}
    </Page>
  );
}
