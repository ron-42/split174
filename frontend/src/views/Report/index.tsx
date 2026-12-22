import type { ReactNode } from "react";
import { Link, Navigate, useParams } from "react-router";
import { IrsLink, RulesDialog } from "@/components/RulesDialog";
import { Page } from "@/components/Shell";
import { BucketName, SplitBar } from "@/components/SplitBar";
import { LoadError } from "@/components/States";
import { writtenBy } from "@/components/TaxEffect";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useCase, useRules } from "@/lib/api";
import { BUCKET_LABEL, BUCKET_NOTE, date, dayOf, money, percent, taxChange } from "@/lib/format";
import { partName } from "@/lib/parts";
import { BUCKETS, type CaseView, type Part, type Result, type WorkItem } from "@/lib/types";

/** One page a CPA can print, check and file. */
export function Report() {
  const id = useParams().id as string;
  const query = useCase(id);
  if (query.isError) {
    return (
      <Page title="CPA report">
        <LoadError error={query.error} retry={() => void query.refetch()} />
      </Page>
    );
  }
  if (query.isPending) {
    return (
      <Page title="CPA report">
        <Skeleton className="h-[720px]" />
      </Page>
    );
  }
  const view = query.data;
  if (!view.result) return <Navigate replace to={`/c/${id}`} />;
  return (
    <Page
      title={`CPA report, ${view.client}`}
      heading={`${view.client}: ${money(view.amount)}`}
      lead={
        <>
          {view.number && `Invoice ${view.number} · `}
          {date(view.period[0])} to {date(view.period[1])} · Work done in {view.work_country}
          {view.is_sample && " · Sample data"}
          {view.mode === "test" && " · Checked by stand-ins, not AI"}
        </>
      }
      actions={
        <>
          <Button asChild>
            <Link to={`/c/${id}`}>Back to the split</Link>
          </Button>
          <Button variant="solid" onClick={() => window.print()}>
            Print report
          </Button>
        </>
      }
    >
      <Sheet view={view} result={view.result} />
    </Page>
  );
}

function Sheet({ view, result }: { view: CaseView; result: Result }) {
  const shown = BUCKETS.filter((bucket) => Number(result.totals[bucket]) !== 0);
  const values = Object.fromEntries(shown.map((bucket) => [bucket, Number(result.totals[bucket])]));
  return (
    <div className="flex flex-col gap-6 print:gap-4 print:text-[11px] print:leading-[15px]">
      <SplitBar
        values={values}
        className="h-8 print:h-5"
        label={shown.map((b) => `${BUCKET_LABEL[b]} ${money(result.totals[b])}`).join(", ")}
      />
      <div className="grid gap-x-10 gap-y-6 md:grid-cols-2 print:grid-cols-2 print:gap-y-3">
        <Block title="The split">
          <dl>
            {shown.map((bucket) => (
              <Row
                key={bucket}
                name={<BucketName bucket={bucket} />}
                note={BUCKET_NOTE[bucket]}
                value={money(result.totals[bucket])}
              />
            ))}
          </dl>
        </Block>
        <Block title="First-year deduction">
          <dl>
            <Row name="With this split" value={money(result.tax.deduction_split)} />
            <Row name="If it were all new software" value={money(result.tax.deduction_all_new)} />
            <Row
              name={`${taxChange(result.tax.tax_effect).word} tax this year, at ${percent(Number(result.tax_rate), 2)}`}
              value={taxChange(result.tax.tax_effect).amount}
            />
          </dl>
          <p className="pt-2 text-xs text-ink-2 print:text-[10px]">
            It only helps this year if the client has taxable income. It is mostly timing: the
            15-year part is still deducted later.
          </p>
        </Block>
      </div>
      <Evidence view={view} result={result} />
      <div className="grid gap-x-10 gap-y-6 md:grid-cols-2 print:grid-cols-2 print:gap-y-3">
        <RulesUsed used={result.rules_used} />
        <div className="flex flex-col gap-6 print:gap-3">
          <Block title="Open points for the CPA">
            {result.open_points.length ? <Points points={result.open_points} /> : <p>None.</p>}
          </Block>
          <Block title="Assumptions">
            <Points points={result.assumptions} />
          </Block>
        </div>
      </div>
      <p className="border-t pt-4 text-xs text-ink-2 print:pt-2 print:text-[10px]">
        Not tax advice. Confirm with a US CPA. {writtenBy(result, view.mode)} The contractor
        approved this split on {dayOf(view.updated_at)}. Made with Split174.
      </p>
    </div>
  );
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h2 className="border-b pb-2 text-base font-semibold print:pb-1 print:text-[12px]">{title}</h2>
      <div className="pt-2">{children}</div>
    </section>
  );
}

function Row({ name, note, value }: { name: ReactNode; note?: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-1">
      <dt>
        {name} {note && <span className="ml-1 text-xs text-ink-3 print:text-[10px]">{note}</span>}
      </dt>
      <dd className="font-medium">{value}</dd>
    </div>
  );
}

function Points({ points }: { points: string[] }) {
  return (
    <ul className="flex list-disc flex-col gap-1 pl-4 text-ink-2 print:gap-0">
      {points.map((point) => (
        <li key={point}>{point}</li>
      ))}
    </ul>
  );
}

function Proof({ item }: { item: WorkItem }) {
  const text = item.id.replace("PR-", "PR #");
  const link = (
    <a href={item.url ?? ""} className="underline underline-offset-4">
      {text}
    </a>
  );
  return <span className="mr-2 inline-block">{item.url ? link : text}</span>;
}

function Evidence({ view, result }: { view: CaseView; result: Result }) {
  const parts = result.lines.flatMap((line) => line.parts.map((part) => ({ line, part })));
  const decidedBy = (part: Part, items: WorkItem[]) => {
    if (part.bucket === "needs_review") return "Not decided";
    const settled = items.some((item) => item.mixed || item.decided_by === "contractor");
    if (!part.hours || settled) return "Contractor";
    return [...new Set(items.flatMap((item) => item.rule_id ?? []))].join(", ");
  };
  return (
    <Block title="Evidence for every dollar">
      <div className="overflow-x-auto" role="region" aria-label="Evidence table" tabIndex={0}>
        <table className="w-full min-w-[640px] text-left print:min-w-0">
          <thead>
            <tr className="text-xs text-ink-3 *:pr-4 *:pb-1 *:last:pr-0 *:font-medium print:text-[10px]">
              <th>Work</th>
              <th>Proof</th>
              <th>Decided by</th>
              <th>Bucket</th>
              <th className="text-right">Hours</th>
              <th className="text-right">Amount</th>
            </tr>
          </thead>
          <tbody>
            {parts.map(({ line, part }) => {
              const items = view.items.filter((item) => part.item_ids.includes(item.id));
              const requests = items.filter((item) => !item.statement_only);
              const stated = items.length > requests.length || !part.hours;
              return (
                <tr key={part.id} className="border-t *:py-1.5 *:pr-4 *:last:pr-0 print:*:py-0.5">
                  <td className="max-w-80">{partName(view, line, part)}</td>
                  <td>
                    {requests.map((item) => (
                      <Proof key={item.id} item={item} />
                    ))}
                    {stated && "Contractor’s statement"}
                  </td>
                  <td>{decidedBy(part, items)}</td>
                  <td>{BUCKET_LABEL[part.bucket]}</td>
                  <td className="text-right">{part.hours && Number(part.hours)}</td>
                  <td className="text-right">{money(part.amount)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Block>
  );
}

function RulesUsed({ used }: { used: string[] }) {
  const rules = useRules().data?.rules.filter((rule) => used.includes(rule.id)) ?? [];
  return (
    <Block title="Rules used">
      <ul className="flex flex-col gap-1 text-ink-2 print:gap-0">
        {rules.map((rule) => (
          <li key={rule.id}>
            <span className="font-mono text-ink">{rule.id}</span> {rule.text}
            {rule.source && ` Section ${rule.source}.`}
            {rule.note && ` ${rule.note}.`}
          </li>
        ))}
      </ul>
      <p className="pt-2">
        <IrsLink>IRS Notice 2023-63</IrsLink>
      </p>
      <div className="print:hidden">
        <RulesDialog>Read all the rules</RulesDialog>
      </div>
    </Block>
  );
}
