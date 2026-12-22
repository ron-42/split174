import { useSearchParams } from "react-router";
import type { ReactNode } from "react";
import { BUCKET_LABEL, BUCKET_NOTE, hours, money, shortMoney } from "@/lib/format";
import { partName } from "@/lib/parts";
import { BUCKETS, type Part, type SharedView } from "@/lib/types";
import { EvidencePanel } from "./Evidence";
import { BucketName, LineBar } from "./SplitBar";

/** The invoice, with every line cut into the parts it is made of. Click one to see its proof. */
export function InvoiceSplit({
  view,
  footer,
}: {
  view: SharedView;
  footer?: (part: Part) => ReactNode;
}) {
  const [params, setParams] = useSearchParams();
  const lines = view.result?.lines ?? [];
  const parts = lines.flatMap((line) => line.parts);
  const open = parts.find((part) => part.id === params.get("part")) ?? null;
  const show = (id: string | null) =>
    setParams(
      (old) => {
        if (id) old.set("part", id);
        else old.delete("part");
        return old;
      },
      { replace: true, preventScrollReset: true },
    );

  const sorted = (of: Part[]) =>
    of.toSorted((a, b) => BUCKETS.indexOf(a.bucket) - BUCKETS.indexOf(b.bucket));

  return (
    <>
      {lines.map((line) => (
        <section key={line.id} aria-labelledby={`${line.id}-heading`} className="flex flex-col gap-4">
          <div className="flex items-end justify-between gap-4">
            <h2 id={`${line.id}-heading`} className="min-w-0">
              <span className="block text-base font-semibold break-words">{line.description}</span>
              {line.hours && line.rate && (
                <span className="block text-ink-2">
                  {hours(line.hours)} at {money(line.rate)}
                </span>
              )}
            </h2>
            <p className="text-3xl font-semibold tracking-[-0.02em]">{money(line.amount)}</p>
          </div>
          <LineBar
            current={open?.id ?? null}
            onOpen={show}
            segments={sorted(line.parts).map((part) => ({
              id: part.id,
              bucket: part.bucket,
              weight: Math.abs(Number(part.amount)),
              text: shortMoney(part.amount),
              label: `${money(part.amount)}, ${BUCKET_LABEL[part.bucket]}: ${partName(view, line, part)}`,
            }))}
          />
          <PartList parts={line.parts} about={(part) => partName(view, line, part)} onOpen={show} />
        </section>
      ))}
      <EvidencePanel
        view={view}
        part={open}
        onClose={() => show(null)}
        footer={open && footer?.(open)}
      />
    </>
  );
}

function PartList({
  parts,
  about,
  onOpen,
}: {
  parts: Part[];
  about: (part: Part) => string;
  onOpen: (id: string) => void;
}) {
  const cents = (of: Part[]) => of.reduce((sum, part) => sum + Math.round(Number(part.amount) * 100), 0);
  const groups = BUCKETS.map((bucket) => ({
    bucket,
    parts: parts.filter((part) => part.bucket === bucket),
  })).filter((group) => group.parts.length > 0);
  return (
    <div className="grid gap-x-10 gap-y-8 pt-2 lg:grid-cols-2">
      {groups.map((group) => (
        <div key={group.bucket} className={group.bucket === "new_software" ? "lg:row-span-3" : ""}>
          <h3 className="flex items-baseline justify-between gap-4 pb-2">
            <span>
              <BucketName bucket={group.bucket} className="font-semibold" />
              <span className="block text-xs font-normal text-ink-3">
                {BUCKET_NOTE[group.bucket]}
              </span>
            </span>
            <span className="text-base font-semibold">
              {money(String(cents(group.parts) / 100))}
            </span>
          </h3>
          <ul className="border-t">
            {group.parts.map((part) => (
              <li key={part.id} className="border-b">
                <button
                  type="button"
                  onClick={() => onOpen(part.id)}
                  className="grid min-h-11 w-full grid-cols-[1fr_auto_80px] items-center gap-3 text-left hover:bg-surface"
                >
                  <span className="truncate">{about(part)}</span>
                  <span className="text-right text-ink-3">{part.hours && `${Number(part.hours)} h`}</span>
                  <span className="text-right">{money(part.amount)}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}
