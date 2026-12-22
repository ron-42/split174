import { cn } from "cn";
import { TriangleAlertIcon } from "lucide-react";
import { BUCKET_LABEL } from "@/lib/format";
import { BUCKETS, type Bucket } from "@/lib/types";

const TONE: Record<Bucket, string> = {
  new_software: "tone-new_software",
  maintenance: "tone-maintenance",
  other: "tone-other",
  needs_review: "tone-needs_review",
  us_work: "tone-us_work",
};

export function Swatch({ bucket, className }: { bucket: Bucket; className?: string }) {
  return (
    <span aria-hidden className={cn("size-3 shrink-0 rounded-[3px]", TONE[bucket], className)} />
  );
}

/** A bucket's tone and its name. The name is always there: tone alone is never the message. */
export function BucketName({ bucket, className }: { bucket: Bucket; className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-2 whitespace-nowrap", className)}>
      <Swatch bucket={bucket} />
      {BUCKET_LABEL[bucket]}
      {bucket === "needs_review" && <TriangleAlertIcon aria-hidden className="size-3.5" />}
    </span>
  );
}

/** Proportions as ink. `values` can be dollars or hours. `rest` is work not read yet. */
export function SplitBar({
  values,
  rest = 0,
  label,
  className,
}: {
  values: Partial<Record<Bucket, number>>;
  rest?: number;
  label: string;
  className?: string;
}) {
  const shown = BUCKETS.filter((bucket) => (values[bucket] ?? 0) > 0);
  return (
    <div role="img" aria-label={label} className={cn("flex h-3 w-full gap-0.5", className)}>
      {shown.map((bucket) => (
        <span
          key={bucket}
          className={cn("min-w-1 rounded-[3px] transition-[flex-grow] duration-180", TONE[bucket])}
          style={{ flexGrow: values[bucket], flexBasis: 0 }}
        />
      ))}
      {rest > 0 && (
        <span
          className="min-w-1 rounded-[3px] border border-dashed border-control"
          style={{ flexGrow: rest, flexBasis: 0 }}
        />
      )}
    </div>
  );
}

export type Segment = { id: string; bucket: Bucket; weight: number; text: string; label: string };

/** The invoice line itself, cut into parts. Each part opens its evidence. */
export function LineBar({
  segments,
  current,
  onOpen,
}: {
  segments: Segment[];
  current: string | null;
  onOpen: (id: string) => void;
}) {
  return (
    <div className="flex h-16 w-full gap-0.5 sm:h-20">
      {segments.map((segment) => (
        <button
          type="button"
          key={segment.id}
          aria-label={segment.label}
          aria-current={current === segment.id || undefined}
          title={segment.label}
          onClick={() => onOpen(segment.id)}
          style={{ flexGrow: segment.weight, flexBasis: 0 }}
          className={cn(
            "@container min-w-1 overflow-hidden rounded-(--radius-sm) text-left transition-opacity duration-150 hover:opacity-80 focus-visible:z-10",
            TONE[segment.bucket],
            current === segment.id && "outline-2 outline-offset-2 outline-ink",
          )}
        >
          <span className="hidden h-full items-end p-2 text-xs font-medium @min-[56px]:flex">
            {segment.text}
          </span>
        </button>
      ))}
    </div>
  );
}
