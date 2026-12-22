import { cn } from "cn";
import { ExternalLinkIcon } from "lucide-react";
import type { ReactNode } from "react";
import { useRules } from "@/lib/api";
import { BUCKET_LABEL, toBucket } from "@/lib/format";
import { Button } from "./ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from "./ui/dialog";
import { Skeleton } from "./ui/skeleton";

export function IrsLink({ children }: { children: ReactNode }) {
  const rules = useRules();
  return (
    <a
      href={rules.data?.notice_url ?? "https://www.irs.gov/pub/irs-drop/n-23-63.pdf"}
      target="_blank"
      rel="noreferrer"
      className="inline-flex items-center gap-1 underline decoration-control underline-offset-4 hover:decoration-ink"
    >
      {children}
      <ExternalLinkIcon aria-hidden className="size-3.5" />
      <span className="sr-only">(opens in a new tab)</span>
    </a>
  );
}

/** All eight rules in plain English. `highlight` marks the one that decided this part. */
export function RulesDialog({ highlight, children }: { highlight?: string; children: ReactNode }) {
  const rules = useRules();
  return (
    <Dialog>
      <DialogTrigger asChild>
        <Button variant="link" className="min-h-11 self-start">
          {children}
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogTitle className="pr-10 text-xl font-semibold">The rules we use</DialogTitle>
        <DialogDescription className="text-ink-2">
          Our plain-English reading of <IrsLink>IRS Notice 2023-63</IrsLink>, which is interim
          guidance. Not tax advice. Confirm with a US CPA.
        </DialogDescription>
        {rules.isPending && <Skeleton className="h-80" />}
        {rules.isError && <p role="alert">The rules couldn’t load. Close this and try again.</p>}
        <ol className="flex flex-col">
          {rules.data?.rules.map((rule) => (
            <li
              key={rule.id}
              aria-current={rule.id === highlight || undefined}
              className={cn(
                "grid grid-cols-[40px_1fr] gap-x-2 border-t py-3",
                rule.id === highlight && "-mx-3 rounded-(--radius) border-transparent bg-surface px-3",
              )}
            >
              <span className="font-mono text-ink-2">{rule.id}</span>
              <div>
                <p>{rule.text}</p>
                <p className="text-xs text-ink-3">
                  {BUCKET_LABEL[toBucket(rule.bucket)]}
                  {rule.source ? ` · Section ${rule.source}` : ""}
                  {rule.note ? ` · ${rule.note}` : ""}
                </p>
              </div>
            </li>
          ))}
        </ol>
      </DialogContent>
    </Dialog>
  );
}
