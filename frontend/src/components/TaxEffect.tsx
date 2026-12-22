import { money, percent, taxChange } from "@/lib/format";
import type { Result } from "@/lib/types";
import { IrsLink } from "./RulesDialog";

/** Both first-year deductions on one scale, and what the difference is worth. */
export function TaxEffect({ result }: { result: Result }) {
  const { tax } = result;
  const effect = taxChange(tax.tax_effect);
  const rows = [
    { name: "With this split", amount: tax.deduction_split, tone: "bg-ink" },
    { name: "If it were all new software", amount: tax.deduction_all_new, tone: "bg-control" },
  ];
  const most = Math.max(...rows.map((row) => Number(row.amount)), 0.01);
  return (
    <section aria-labelledby="tax-heading" className="grid gap-x-10 gap-y-6 border-t pt-8 lg:grid-cols-2">
      <div className="flex flex-col gap-4">
        <h2 id="tax-heading" className="text-base font-semibold">
          First-year deduction
        </h2>
        <dl className="flex flex-col gap-3">
          {rows.map((row) => (
            <div key={row.name} className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1.5">
              <dt className="text-ink-2">{row.name}</dt>
              <dd className="font-medium">{money(row.amount)}</dd>
              <dd
                aria-hidden
                className={`col-span-2 h-1.5 min-w-0.5 rounded-[3px] ${row.tone}`}
                style={{ width: `${(Math.max(0, Number(row.amount)) / most) * 100}%` }}
              />
            </div>
          ))}
        </dl>
      </div>
      <div className="flex flex-col gap-2">
        <p className="text-base">
          <strong className="font-semibold">
            {effect.amount} {effect.word.toLowerCase()} tax this year
          </strong>
          , at a {percent(Number(result.tax_rate), 2)} rate on {money(tax.difference.replace("-", ""))}{" "}
          {Number(tax.difference) < 0 ? "less" : "more"} deduction.
        </p>
        <ul className="flex list-disc flex-col gap-1 pl-4 text-ink-2">
          <li>It only helps this year if the client has taxable income.</li>
          <li>It is mostly timing. The 15-year part is still deducted later.</li>
          <li>Not tax advice. Confirm with a US CPA.</li>
          <li>
            Our reading of <IrsLink>IRS Notice 2023-63</IrsLink>
          </li>
        </ul>
      </div>
    </section>
  );
}

export function Notes({ result, by }: { result: Result; by: string }) {
  return (
    <div className="grid gap-x-10 gap-y-8 border-t pt-8 lg:grid-cols-2">
      <section className="flex flex-col gap-2">
        <h2 className="text-base font-semibold">Summary</h2>
        <p className="max-w-prose whitespace-pre-line text-ink-2">{result.summary.text}</p>
        <p className="text-xs text-ink-3">{by}</p>
      </section>
      <div className="flex flex-col gap-8">
        <section className="flex flex-col gap-2">
          <h2 className="text-base font-semibold">Still open</h2>
          {result.open_points.length ? (
            <List points={result.open_points} />
          ) : (
            <p className="text-ink-2">Nothing. Every hour is placed and every question is answered.</p>
          )}
        </section>
        <section className="flex flex-col gap-2">
          <h2 className="text-base font-semibold">We assumed</h2>
          <List points={result.assumptions} />
        </section>
      </div>
    </div>
  );
}

function List({ points }: { points: string[] }) {
  return (
    <ul className="flex list-disc flex-col gap-1 pl-4 text-ink-2">
      {points.map((point) => (
        <li key={point}>{point}</li>
      ))}
    </ul>
  );
}

/** Who wrote the summary. Code checked every number in it either way. */
export function writtenBy(result: Result, mode: string): string {
  if (result.summary.by !== "agent") return "Written from a template.";
  const writer = mode === "test" ? "a stand-in" : "AI";
  return `Written by ${writer}. Code checked that every number matches the result.`;
}
