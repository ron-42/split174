import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, Navigate, useParams } from "react-router";
import { InvoiceSplit } from "@/components/InvoiceSplit";
import { Page } from "@/components/Shell";
import { LoadError } from "@/components/States";
import { Notes, TaxEffect, writtenBy } from "@/components/TaxEffect";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/skeleton";
import { call, useCase } from "@/lib/api";
import { date } from "@/lib/format";
import type { CaseView } from "@/lib/types";
import { useCaseEvents } from "@/lib/events";

export function Result() {
  const id = useParams().id as string;
  const query = useCase(id);
  if (query.isError) {
    return (
      <Page title="Result">
        <LoadError error={query.error} retry={() => void query.refetch()} />
      </Page>
    );
  }
  if (query.isPending) return <ResultSkeleton />;
  const view = query.data;
  if (view.status === "finalizing") return <Finishing id={id} />;
  if (view.status === "needs_review") return <Navigate replace to={`/c/${id}/review`} />;
  if (view.status !== "done" || !view.result) return <Navigate replace to={`/c/${id}/run`} />;

  return (
    <Page
      title={view.client}
      lead={
        <>
          {view.number && `Invoice ${view.number} · `}
          {date(view.period[0])} to {date(view.period[1])}
          {view.is_sample && " · Sample data"}
        </>
      }
      actions={
        <>
          <Button asChild>
            <Link to={`/c/${id}/report`}>CPA report</Link>
          </Button>
          <ShareDialog view={view} />
        </>
      }
    >
      <InvoiceSplit view={view} />
      <TaxEffect result={view.result} />
      <Notes result={view.result} by={writtenBy(view.result, view.mode)} />
    </Page>
  );
}

/** Between "Approve" and the result. Usually a second or two. */
function Finishing({ id }: { id: string }) {
  const queries = useQueryClient();
  const [refresh] = useState(
    () => () => void queries.invalidateQueries({ queryKey: ["case", id] }),
  );
  useCaseEvents(id, refresh);
  return <ResultSkeleton status="Splitting every dollar…" />;
}

function ResultSkeleton({ status = "Loading…" }: { status?: string }) {
  return (
    <Page title="Result" heading={<span role="status">{status}</span>}>
      <Skeleton className="h-12" />
      <Skeleton className="h-20" />
      <div className="grid gap-10 lg:grid-cols-2">
        <Skeleton className="h-72" />
        <Skeleton className="h-72" />
      </div>
    </Page>
  );
}

function ShareDialog({ view }: { view: CaseView }) {
  const queries = useQueryClient();
  const [copied, setCopied] = useState(false);
  const share = useMutation({
    mutationFn: (active: boolean) => call(`/cases/${view.id}/share`, { active }),
    onSuccess: () => queries.invalidateQueries({ queryKey: ["case", view.id] }),
  });
  const link = view.share_token && `${window.location.origin}/s/${view.share_token}`;
  return (
    <Dialog onOpenChange={() => setCopied(false)}>
      <DialogTrigger asChild>
        <Button variant="solid">Share with client</Button>
      </DialogTrigger>
      <DialogContent>
        <DialogTitle className="pr-10 text-xl font-semibold">Share with client</DialogTitle>
        <DialogDescription className="text-ink-2">
          Anyone with the link can read this split and its proof, ask questions and flag a part. They
          can’t see your other invoices. You can turn the link off at any time.
        </DialogDescription>
        {share.isError && <p role="alert">{share.error.message}</p>}
        {link ? (
          <div className="flex flex-col gap-4">
            <div className="flex flex-col gap-2 sm:flex-row">
              <Input
                readOnly
                aria-label="Client link"
                value={link}
                onFocus={(event) => event.target.select()}
                className="font-mono"
              />
              <Button
                variant="solid"
                onClick={async () => {
                  await navigator.clipboard.writeText(link);
                  setCopied(true);
                }}
              >
                <span aria-live="polite">{copied ? "Copied" : "Copy link"}</span>
              </Button>
            </div>
            <div className="flex flex-wrap items-center gap-4">
              <Button asChild variant="link">
                <a href={link} target="_blank" rel="noreferrer">
                  See what they see
                </a>
              </Button>
              <Button variant="link" disabled={share.isPending} onClick={() => share.mutate(false)}>
                Turn the link off
              </Button>
            </div>
          </div>
        ) : (
          <Button
            variant="solid"
            className="self-start"
            disabled={share.isPending}
            onClick={() => share.mutate(true)}
          >
            {share.isPending ? "Creating…" : "Create link"}
          </Button>
        )}
      </DialogContent>
    </Dialog>
  );
}
