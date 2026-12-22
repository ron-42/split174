import { Link } from "react-router";
import { Page } from "@/components/Shell";
import { SplitBar } from "@/components/SplitBar";
import { Empty, LoadError } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useCases } from "@/lib/api";
import { BUCKET_LABEL, STATUS_LABEL, dateTime, money } from "@/lib/format";
import { BUCKETS, type CaseRow } from "@/lib/types";

const NEXT: Partial<Record<CaseRow["status"], string>> = { needs_review: "/review", done: "" };

export function Invoices() {
  const query = useCases();
  const start = (
    <Button asChild variant="solid">
      <Link to="/new">New split</Link>
    </Button>
  );
  return (
    <Page title="Invoices" actions={query.data?.length ? start : undefined}>
      {query.isPending && (
        <div className="flex flex-col gap-2">
          {[1, 2, 3, 4].map((row) => (
            <Skeleton key={row} className="h-14" />
          ))}
        </div>
      )}
      {query.isError && <LoadError error={query.error} retry={() => void query.refetch()} />}
      {query.data?.length === 0 && (
        <Empty title="Split your first invoice" action={start}>
          Add an invoice, a time log and a public GitHub repo. You’ll see what each dollar paid for
          and the proof behind it. The form opens with a sample filled in.
        </Empty>
      )}
      {query.data && query.data.length > 0 && <Table rows={query.data} />}
    </Page>
  );
}

function Table({ rows }: { rows: CaseRow[] }) {
  return (
    <ul className="border-t">
      {rows.map((row) => (
        <li key={row.id} className="border-b">
          <Link
            to={`/c/${row.id}${NEXT[row.status] ?? "/run"}`}
            className="grid grid-cols-[1fr_auto] items-center gap-x-6 gap-y-2 py-3 hover:bg-surface md:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_110px_160px]"
          >
            <span className="min-w-0">
              <span className="block truncate font-medium">{row.client}</span>
              <span className="block truncate text-xs text-ink-3">
                {row.number ? `Invoice ${row.number}` : "No number"} · {dateTime(row.updated_at)}
              </span>
            </span>
            <span className="order-last col-span-2 md:order-none md:col-span-1">
              {row.totals ? (
                <SplitBar
                  values={Object.fromEntries(BUCKETS.map((b) => [b, Number(row.totals?.[b])]))}
                  label={BUCKETS.filter((b) => Number(row.totals?.[b]))
                    .map((b) => `${BUCKET_LABEL[b]} ${money(row.totals?.[b] ?? "0")}`)
                    .join(", ") || "Adds up to $0.00"}
                />
              ) : (
                <SplitBar values={{}} rest={1} label="Not split yet" />
              )}
            </span>
            <span className="text-right font-medium">{money(row.amount)}</span>
            <span className="text-ink-2 max-md:col-span-2 max-md:text-xs md:text-right">
              {STATUS_LABEL[row.status]}
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
