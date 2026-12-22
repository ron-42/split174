import { ExternalLinkIcon } from "lucide-react";
import type { ReactNode } from "react";
import { useRules } from "@/lib/api";
import { BUCKET_NOTE, date, hours, money, toBucket } from "@/lib/format";
import type { Part, Quote, Release, SharedView, Verdict, WorkItem } from "@/lib/types";
import { RulesDialog } from "./RulesDialog";
import { BucketName } from "./SplitBar";
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "./ui/sheet";

const SOURCE: Record<string, string> = {
  title: "Title",
  body: "Description",
  issue: "Linked issue",
  file: "Changed file",
  comment: "Comment",
  time_entry: "Time entry",
};

const DECIDED: Record<WorkItem["decided_by"], string> = {
  agent: "One check was enough: this is the cautious bucket.",
  agreement: "Two separate checks agreed.",
  release_check: "The release check decided. The code it fixes wasn’t out yet.",
  contractor: "The contractor decided.",
  failed: "It couldn’t be checked.",
  nobody: "Not decided yet.",
};

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-2 border-t px-6 py-5">
      <h3 className="text-xs font-medium text-ink-3">{title}</h3>
      {children}
    </section>
  );
}

/** The exact words the decision rests on, marked inside the text around them. */
function QuoteBlock({ quote }: { quote: Quote }) {
  return (
    <figure className="flex flex-col gap-1">
      <blockquote className="rounded-(--radius) bg-surface p-3 text-sm break-words whitespace-pre-line text-ink-3">
        {quote.before}
        <mark className="bg-transparent font-medium text-ink underline decoration-2 underline-offset-4">
          {quote.quote}
        </mark>
        {quote.after}
      </blockquote>
      <figcaption className="text-xs text-ink-3">{SOURCE[quote.source] ?? quote.source}</figcaption>
    </figure>
  );
}

function ReleaseProof({ release }: { release: Release }) {
  return (
    <>
      <p>{release.reason}</p>
      <ul className="flex flex-col gap-1 text-xs text-ink-2">
        {release.proof.map((proof) => (
          <li key={proof.commit}>
            Code from <span className="font-mono">{proof.commit.slice(0, 7)}</span>, {date(proof.date)}
            {proof.released_in.length > 0 && <>, released in {proof.released_in.join(", ")}</>}
          </li>
        ))}
      </ul>
    </>
  );
}

function VerdictRow({ name, verdict }: { name: string; verdict: Verdict }) {
  return (
    <li className="flex flex-col gap-0.5">
      <span className="flex items-center justify-between gap-2">
        <span className="font-medium">{name}</span>
        <BucketName bucket={toBucket(verdict.bucket)} className="text-xs" />
      </span>
      <span className="text-ink-2">{verdict.reason}</span>
    </li>
  );
}

function RuleLine({ id }: { id: string }) {
  const rule = useRules().data?.rules.find((found) => found.id === id);
  return (
    <>
      <p>
        <span className="font-mono text-ink-2">{id}</span> {rule?.text}
      </p>
      <RulesDialog highlight={id}>Read all the rules</RulesDialog>
    </>
  );
}

/** Everything known about one piece of work. `settled` is true when the contractor split it. */
export function ItemEvidence({ item, settled = false }: { item: WorkItem; settled?: boolean }) {
  const quotes = item.classifier?.evidence ?? [];
  return (
    <>
      <Section title={item.kind === "pr" ? item.id.replace("PR-", "Pull request #") : "Work"}>
        <p className="font-medium break-words">{item.title}</p>
        {item.url && (
          <a
            href={item.url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex min-h-11 items-center gap-1.5 self-start underline decoration-control underline-offset-4 hover:decoration-ink"
          >
            Open on GitHub <ExternalLinkIcon aria-hidden className="size-3.5" />
            <span className="sr-only">(opens in a new tab)</span>
          </a>
        )}
        {item.statement_only && (
          <p className="text-ink-2">Contractor’s statement only. There is no pull request.</p>
        )}
      </Section>
      {quotes.length > 0 && (
        <Section title="What it says">
          {quotes.map((quote) => (
            <QuoteBlock key={quote.source + quote.quote} quote={quote} />
          ))}
        </Section>
      )}
      {item.release && (
        <Section title="Was it already released?">
          <ReleaseProof release={item.release} />
        </Section>
      )}
      {item.rule_id && !settled && (
        <Section title="Rule">
          <RuleLine id={item.rule_id} />
        </Section>
      )}
      <Section title="Who decided">
        <p>{settled ? "The contractor gave the hours for each side." : DECIDED[item.decided_by]}</p>
        {(item.classifier || item.checker) && (
          <ul className="mt-1 flex flex-col gap-3">
            {item.classifier && <VerdictRow name="First check" verdict={item.classifier} />}
            {item.checker && <VerdictRow name="Blind second check" verdict={item.checker} />}
          </ul>
        )}
      </Section>
    </>
  );
}

/** The proof behind one part of the invoice. */
export function EvidencePanel({
  view,
  part,
  onClose,
  footer,
}: {
  view: SharedView;
  part: Part | null;
  onClose: () => void;
  footer?: ReactNode;
}) {
  return (
    <Sheet open={part !== null} onOpenChange={(open) => !open && onClose()}>
      {part && (
        <SheetContent aria-describedby="part-note">
          <PartEvidence view={view} part={part} />
          {footer && <div className="mt-auto border-t px-6 py-5">{footer}</div>}
        </SheetContent>
      )}
    </Sheet>
  );
}

function noEntry(part: Part): string {
  if (part.hours) return "These hours were billed but aren’t in the time log.";
  return part.bucket === "needs_review"
    ? "None. This line isn’t split by hours. It is left for the CPA."
    : "None. This line isn’t split by hours. The contractor said what it was for.";
}

function PartEvidence({ view, part }: { view: SharedView; part: Part }) {
  const entry = view.entries.find((found) => found.id === part.entry_id);
  const items = view.items.filter((item) => part.item_ids.includes(item.id));
  return (
    <>
      <div className="flex flex-col gap-1 px-6 pt-6 pb-5">
        <BucketName bucket={part.bucket} className="font-medium" />
        <SheetTitle className="text-3xl font-semibold tracking-[-0.02em]">
          {money(part.amount)}
        </SheetTitle>
        <SheetDescription id="part-note" className="text-ink-2">
          {part.hours && `${hours(part.hours)} · `}
          {BUCKET_NOTE[part.bucket]}
        </SheetDescription>
      </div>
      <Section title="Time entry">
        {entry ? (
          <p>
            {entry.description}
            <span className="block text-xs text-ink-3">
              {date(entry.date)} · {hours(entry.hours)} logged
            </span>
          </p>
        ) : (
          <p>{noEntry(part)}</p>
        )}
      </Section>
      {items.map((item) => (
        <ItemEvidence
          key={item.id}
          item={item}
          settled={item.mixed && part.bucket !== "needs_review"}
        />
      ))}
    </>
  );
}
