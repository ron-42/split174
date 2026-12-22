import type { ReactNode } from "react";
import { Page } from "@/components/Shell";
import { BucketName } from "@/components/SplitBar";
import { Empty, LoadError } from "@/components/States";
import { Skeleton } from "@/components/ui/skeleton";
import { useEvals } from "@/lib/api";
import { cost, count, dayOf, percent, toBucket } from "@/lib/format";
import type { Evals as Report, PackSide, Score, VerdictBucket } from "@/lib/types";

type Measured = Extract<Report, { available: true }>;
const share = (part: number, whole: number) => (whole ? percent(part / whole) : "–");

export function Evals() {
  const query = useEvals();
  return (
    <Page title="Accuracy" lead="Measured against pull requests a person labelled by hand.">
      {query.isPending && (
        <>
          <Skeleton className="h-24" />
          <Skeleton className="h-64" />
        </>
      )}
      {query.isError && <LoadError error={query.error} retry={() => void query.refetch()} />}
      {query.data?.available === false && (
        <Empty title="Not measured yet">
          The pull requests still have to be labelled by hand. Until then there is no accuracy
          number, and we won’t guess one. This page fills in after the first real run.
        </Empty>
      )}
      {query.data?.available && <Numbers report={query.data} />}
    </Page>
  );
}

function Numbers({ report }: { report: Measured }) {
  const { app } = report;
  return (
    <>
      <section className="flex flex-col gap-1">
        <h2 className="text-xs font-medium text-ink-3">Dangerous errors</h2>
        <p className="text-3xl font-semibold tracking-[-0.02em]">
          {app.dangerous} of {app.could_be_dangerous}
        </p>
        <p className="max-w-prose text-ink-2">
          New software that we called maintenance or other work. This is the costly mistake: the
          client would deduct too much, too early.
        </p>
        <p className="text-xs text-ink-3">
          {count(app.total, "pull request")} the prompts were never tuned on, {dayOf(report.at)}.{" "}
          {report.models.join(" and ")}.
        </p>
      </section>

      <Table
        head={["Approach", "Dangerous errors", "Right", "Decided without a question"]}
        rows={[
          ["Split174", app] as const,
          ["First check alone", report.classifier_alone] as const,
          ["Title says “fix”", report.title_says_fix] as const,
        ].map(([name, score]) => [
          name,
          `${score.dangerous} of ${score.could_be_dangerous}`,
          `${share(score.right, score.total)} (${score.right} of ${score.total})`,
          share(score.decided, score.total),
        ])}
      />
      <Table
        head={["Hand label", "Right", "Share"]}
        rows={(Object.entries(app.per_bucket) as [VerdictBucket, Score["per_bucket"]["other"]][]).map(
          ([bucket, n]) => [
            <BucketName key={bucket} bucket={toBucket(bucket)} />,
            `${n.right} of ${n.total}`,
            share(n.right, n.total),
          ],
        )}
      />

      <dl className="grid gap-x-10 border-t sm:grid-cols-2">
        <Fact name={`Same answer in all ${report.runs} runs`}>
          {report.same_across_runs.same} of {report.same_across_runs.total}
        </Fact>
        <Fact name="Checks thrown out for a made-up quote">
          {report.quotes_rejected} of {report.checks}
        </Fact>
        <Fact name="Cost per pull request">{cost(String(report.cost_per_item))}</Fact>
        <Fact name="Cost and time for the sample invoice">
          {report.invoice
            ? `${cost(report.invoice.cost)}, ${Math.round(report.invoice.seconds)} s`
            : "Not measured yet"}
        </Fact>
      </dl>

      {report.packs && <Packs packs={report.packs} />}
      <Wrong wrong={report.wrong} />
    </>
  );
}

function Packs({ packs }: { packs: NonNullable<Measured["packs"]> }) {
  const row = (name: string, side: PackSide) => [
    name,
    side.input_tokens.toLocaleString("en-US"),
    side.cached_tokens.toLocaleString("en-US"),
    `${side.right} of ${side.total}`,
    `${side.dangerous} of ${side.could_be_dangerous}`,
  ];
  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-base font-semibold">
        {packs.total_reduction === null
          ? "Tokens on the first check"
          : `${percent(packs.total_reduction)} fewer tokens on the first check`}
      </h2>
      <p className="max-w-prose text-ink-2">
        {packs.median_reduction !== null &&
          `${percent(packs.median_reduction)} for the median pull request. `}
        {packs.ships
          ? "The smaller pack makes no more dangerous errors."
          : "The smaller pack makes more dangerous errors, so we don’t use it."}{" "}
        Cached tokens are shown apart, because caching is not a reduction.
      </p>
      <Table
        head={["Evidence", "Input tokens", "Of those, cached", "Right", "Dangerous errors"]}
        rows={[row("Full pull request", packs.full), row("Small pack", packs.small)]}
      />
    </section>
  );
}

function Wrong({ wrong }: { wrong: Measured["wrong"] }) {
  return (
    <section>
      <h2 className="pb-3 text-base font-semibold">What we got wrong</h2>
      {wrong.length === 0 && <p className="text-ink-2">No wrong answers in this set.</p>}
      <ul className="border-t">
        {wrong.map((item) => (
          <li key={item.url} className="flex flex-col gap-1 border-b py-3">
            <a
              href={item.url}
              target="_blank"
              rel="noreferrer"
              className="font-medium underline decoration-control underline-offset-4 hover:decoration-ink"
            >
              {item.title}
            </a>
            <p className="flex flex-wrap gap-x-4 text-ink-2">
              {item.dangerous && <strong className="font-semibold text-ink">Dangerous</strong>}
              <span className="flex gap-2">
                By hand: <BucketName bucket={toBucket(item.label)} />
              </span>
              <span className="flex gap-2">
                We said: <BucketName bucket={toBucket(item.final)} />
              </span>
            </p>
            <p className="text-ink-2">{item.reason}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="flex min-h-11 items-center justify-between gap-4 border-b">
      <dt className="text-ink-2">{name}</dt>
      <dd className="font-medium">{children}</dd>
    </div>
  );
}

function Table({ head, rows }: { head: string[]; rows: ReactNode[][] }) {
  return (
    <div className="overflow-x-auto" role="region" aria-label={head[0]} tabIndex={0}>
      <table className="w-full min-w-[520px] text-left">
        <thead>
          <tr className="text-xs text-ink-3">
            {head.map((name, column) => (
              <th key={name} className={`pr-4 pb-2 font-medium ${column ? "text-right" : ""}`}>
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((cells, row) => (
            <tr key={head[0] + String(row)} className="border-t first:font-medium">
              {cells.map((cell, column) => (
                <td key={head[column]} className={`py-2.5 pr-4 ${column ? "text-right" : ""}`}>
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
