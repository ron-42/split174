import { useMutation, useQueryClient } from "@tanstack/react-query";
import { cn } from "cn";
import { CheckIcon } from "lucide-react";
import { type ReactNode, useLayoutEffect, useState } from "react";
import { Link, Navigate, useNavigate, useParams, useSearchParams } from "react-router";
import { ItemEvidence } from "@/components/Evidence";
import { Page } from "@/components/Shell";
import { BucketName, SplitBar } from "@/components/SplitBar";
import { ErrorNote, LoadError } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError, call, useCase } from "@/lib/api";
import { count, date, hours, money, toBucket } from "@/lib/format";
import {
  type Answer,
  BUCKETS,
  type CaseView,
  type Question,
  type Totals,
  type WorkItem,
} from "@/lib/types";

/** Whole millionths of an hour, so 0.1 + 0.2 is exactly 0.3. */
const units = (value: string) => Math.round(Number(value || 0) * 1_000_000);

function isComplete(question: Question, answer: Answer | undefined): boolean {
  if (!answer) return false;
  if (question.kind !== "hours_split" || answer.choice !== "hours") return true;
  const given = question.parts.map((part) => answer.hours[part.id] ?? "");
  return (
    given.every((value) => value !== "" && Number(value) >= 0) &&
    given.reduce((sum, value) => sum + units(value), 0) === units(question.hours ?? "0")
  );
}

export function Review() {
  const id = useParams().id as string;
  const query = useCase(id);
  if (query.isError) {
    return (
      <Page title="Review">
        <LoadError error={query.error} retry={() => void query.refetch()} />
      </Page>
    );
  }
  if (query.isPending) {
    return (
      <Page title="Review" heading={<Skeleton className="h-7 w-48" />}>
        <Skeleton className="h-3" />
        <Skeleton className="h-96" />
      </Page>
    );
  }
  const view = query.data;
  if (view.status === "done") return <Navigate replace to={`/c/${id}`} />;
  if (view.status !== "needs_review") return <Navigate replace to={`/c/${id}/run`} />;
  return <ReviewForm key={id} view={view} />;
}

function ReviewForm({ view }: { view: CaseView }) {
  const queries = useQueryClient();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [answers, setAnswers] = useState(view.answers);
  const [preview, setPreview] = useState(view.preview);
  const [open, setOpen] = useState<WorkItem | null>(null);

  const { questions } = view;
  const complete = questions.filter((question) => isComplete(question, answers[question.id]));
  const ready = complete.length === questions.length;
  const wanted = Number(params.get("q") ?? 1) - 1;
  const index = Math.min(Math.max(wanted, 0), Math.max(questions.length - 1, 0));
  const question = questions[index];

  const finished = (from: Record<string, Answer>) =>
    Object.fromEntries(
      questions.filter((q) => isComplete(q, from[q.id])).map((q) => [q.id, from[q.id]]),
    );
  // Approved or restarted in another tab: read the case again, and the page follows its status.
  const onError = (error: Error) => {
    if (error instanceof ApiError && error.status === 409) {
      void queries.invalidateQueries({ queryKey: ["case", view.id] });
    }
  };
  const save = useMutation({
    mutationFn: (next: Record<string, Answer>) =>
      call<{ preview: Totals }>(`/cases/${view.id}/review`, { answers: finished(next) }),
    scope: { id: "review" }, // one save after the other, so the last answer wins
    onError,
    onSuccess: (saved) => setPreview(saved.preview),
  });
  const approve = useMutation({
    onError,
    mutationFn: () =>
      call(`/cases/${view.id}/review`, { answers: finished(answers), approve: true }),
    onSuccess: async () => {
      await queries.invalidateQueries({ queryKey: ["case", view.id] });
      await navigate(`/c/${view.id}`);
    },
  });

  const go = (to: number) => {
    if (to >= 0 && to < questions.length) setParams({ q: String(to + 1) }, { replace: true });
  };
  const answer = (value: Answer) => {
    if (!question) return;
    const next = { ...answers, [question.id]: value };
    setAnswers(next);
    if (isComplete(question, value)) save.mutate(next);
  };

  // A layout effect listens before the question is painted, so the first key is never lost.
  useLayoutEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const typing = event.target instanceof HTMLInputElement && event.target.type !== "radio";
      if (typing || open || event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.key === "j") go(index + 1);
      if (event.key === "k") go(index - 1);
      const choice = question?.choices[Number(event.key) - 1];
      if (choice) answer({ choice: choice.id, hours: answers[question.id]?.hours ?? {} });
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const asked = new Set(questions.flatMap((q) => itemsBehind(view, q).map((item) => item.id)));
  const decided = view.items.filter((item) => !asked.has(item.id));

  return (
    <Page
      title={`Review ${view.client}`}
      heading={view.client}
      lead={
        <>
          {money(view.amount)}
          {view.is_sample && " · Sample data"}
        </>
      }
      actions={
        <Button
          variant="solid"
          disabled={!ready || approve.isPending || save.isPending}
          onClick={() => approve.mutate()}
        >
          {approve.isPending ? "Approving…" : "Approve split"}
        </Button>
      }
    >
      {approve.isError && <ErrorNote title="Not approved yet">{approve.error.message}</ErrorNote>}
      {save.isError && (
        <ErrorNote
          title="Your last answer wasn’t saved"
          action={<Button onClick={() => save.mutate(answers)}>Save again</Button>}
        >
          {save.error.message}
        </ErrorNote>
      )}
      {preview && <Preview totals={preview} ready={ready} />}
      {question ? (
        <QuestionCard
          key={question.id}
          view={view}
          question={question}
          position={`Question ${index + 1} of ${questions.length}`}
          answer={answers[question.id]}
          onAnswer={answer}
        >
          {questions.length > 1 && (
            <nav aria-label="Questions" className="flex flex-wrap items-center gap-2">
              <Button disabled={index === 0} onClick={() => go(index - 1)}>
                Previous <Key>K</Key>
              </Button>
              <Button disabled={index === questions.length - 1} onClick={() => go(index + 1)}>
                Next <Key>J</Key>
              </Button>
              <p aria-live="polite" className="ml-2 text-ink-2">
                {ready ? "All answered. You can approve." : `${complete.length} of ${questions.length} answered`}
              </p>
            </nav>
          )}
        </QuestionCard>
      ) : (
        <p className="text-base">
          Both checks agreed on everything, so there is nothing to ask. Look through the work below,
          then approve the split.
        </p>
      )}
      <Decided items={decided} onOpen={setOpen} />
      <Sheet open={open !== null} onOpenChange={(isOpen) => !isOpen && setOpen(null)}>
        {open && (
          <SheetContent>
            <div className="px-6 pt-6 pb-5">
              <SheetTitle className="text-xl font-semibold">Why this bucket</SheetTitle>
              <SheetDescription className="mt-1">
                <BucketName bucket={toBucket(open.bucket)} />
              </SheetDescription>
            </div>
            <ItemEvidence item={open} />
          </SheetContent>
        )}
      </Sheet>
    </Page>
  );
}

function Key({ children }: { children: string }) {
  return (
    <kbd className="hidden rounded-(--radius-sm) border px-1.5 font-mono text-xs text-ink-3 sm:inline">
      {children}
    </kbd>
  );
}

/** What gets approved, moving as answers come in. */
function Preview({ totals, ready }: { totals: Totals; ready: boolean }) {
  const values = Object.fromEntries(BUCKETS.map((bucket) => [bucket, Number(totals[bucket])]));
  const shown = BUCKETS.filter((bucket) => values[bucket] !== 0);
  const words = shown.map((bucket) => `${bucket.replaceAll("_", " ")} ${money(totals[bucket])}`);
  return (
    <section aria-label="The split so far" className="flex flex-col gap-2">
      <SplitBar values={values} label={`The split so far: ${words.join(", ")}`} className="h-6" />
      <div aria-live="polite" className="flex flex-wrap gap-x-6 gap-y-1 text-ink-2">
        <span className="font-medium text-ink">{ready ? "You approve this" : "So far"}</span>
        {shown.map((bucket) => (
          <span key={bucket} className="flex gap-2">
            <BucketName bucket={bucket} />
            {money(totals[bucket])}
          </span>
        ))}
      </div>
    </section>
  );
}

function itemsBehind(view: CaseView, question: Question): WorkItem[] {
  const ids = [question.item_id, ...question.parts.map((part) => part.id.split("/")[0])];
  return view.items.filter((item) => ids.includes(item.id));
}

function QuestionCard({
  view,
  question,
  position,
  answer,
  onAnswer,
  children,
}: {
  view: CaseView;
  question: Question;
  position: string;
  answer: Answer | undefined;
  onAnswer: (answer: Answer) => void;
  children: ReactNode;
}) {
  const entry = view.entries.find((found) => found.id === question.item_id);
  const items = itemsBehind(view, question);
  return (
    <section className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_420px]">
      <div className="flex min-w-0 flex-col gap-6">
      <fieldset className="flex min-w-0 flex-col gap-4">
        <legend className="mb-4">
          <span className="block text-xs text-ink-3">{position}</span>
          <h2 className="text-3xl font-semibold tracking-[-0.02em] text-balance break-words">
            {question.text}
          </h2>
        </legend>
        <div className="flex flex-col gap-2">
          {question.choices.map((choice, number) => (
            <label
              key={choice.id}
              className="flex min-h-14 cursor-pointer items-center gap-3 rounded-(--radius) border border-control px-4 py-2 hover:border-ink has-checked:border-2 has-checked:border-ink has-checked:bg-surface has-checked:px-[15px] has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ink"
            >
              <input
                type="radio"
                name={question.id}
                className="sr-only"
                checked={answer?.choice === choice.id}
                onChange={() => onAnswer({ choice: choice.id, hours: answer?.hours ?? {} })}
              />
              <Key>{String(number + 1)}</Key>
              <span className="grow font-medium">{choice.label}</span>
              {answer?.choice === choice.id && <CheckIcon aria-hidden className="size-4" />}
            </label>
          ))}
        </div>
        {answer?.choice === "hours" && (
          <HoursInputs question={question} answer={answer} onAnswer={onAnswer} />
        )}
      </fieldset>
      {children}
      </div>
      <aside aria-label="Evidence" className="-mt-px min-w-0 lg:border-l">
        {entry && (
          <div className="px-6 py-5">
            <h3 className="text-xs font-medium text-ink-3">Time entry</h3>
            <p className="mt-2">{entry.description}</p>
            <p className="text-xs text-ink-3">
              {date(entry.date)} · {hours(entry.hours)} logged
            </p>
          </div>
        )}
        {items.map((item) => (
          <ItemEvidence key={item.id} item={item} />
        ))}
      </aside>
    </section>
  );
}

function HoursInputs({
  question,
  answer,
  onAnswer,
}: {
  question: Question;
  answer: Answer;
  onAnswer: (answer: Answer) => void;
}) {
  const sum = question.parts.reduce((total, part) => total + units(answer.hours[part.id] ?? ""), 0);
  const left = (units(question.hours ?? "0") - sum) / 1_000_000;
  return (
    <div className="flex flex-col gap-3 rounded-(--radius) bg-surface p-4">
      {question.parts.map((part) => (
        <label key={part.id} className="flex items-center justify-between gap-4">
          <span className="min-w-0 break-words">{part.label}</span>
          <Input
            type="number"
            inputMode="decimal"
            min="0"
            step="any"
            max={question.hours ?? undefined}
            autoComplete="off"
            aria-describedby="hours-left"
            className="w-24 shrink-0 text-right"
            value={answer.hours[part.id] ?? ""}
            onChange={(event) =>
              onAnswer({
                ...answer,
                hours: { ...answer.hours, [part.id]: event.target.value },
              })
            }
          />
        </label>
      ))}
      <p id="hours-left" aria-live="polite" className={cn("text-right", left !== 0 && "font-medium")}>
        {left === 0 && `Adds up to ${hours(question.hours ?? "0")}`}
        {left > 0 && `${hours(left)} left to place`}
        {left < 0 && `${hours(-left)} too many`}
      </p>
    </div>
  );
}

function Decided({ items, onOpen }: { items: WorkItem[]; onOpen: (item: WorkItem) => void }) {
  if (items.length === 0) return null;
  return (
    <details className="border-t" open>
      <summary className="flex min-h-14 items-center text-base font-semibold">
        {count(items.length, "item")} decided without you
      </summary>
      <ul className="border-t">
        {items.map((item) => (
          <li key={item.id} className="border-b">
            <button
              type="button"
              onClick={() => onOpen(item)}
              className="grid min-h-14 w-full grid-cols-[1fr_auto] items-center gap-4 text-left hover:bg-surface"
            >
              <span className="min-w-0">
                <span className="block truncate">{item.title}</span>
                <span className="block truncate text-xs text-ink-3">{item.reason}</span>
              </span>
              <BucketName bucket={toBucket(item.bucket)} />
            </button>
          </li>
        ))}
      </ul>
      <p className="pt-3 text-xs text-ink-3">
        Something here looks wrong? <Link className="underline underline-offset-4" to="/new">Start a new split</Link>{" "}
        with a clearer time entry.
      </p>
    </details>
  );
}
