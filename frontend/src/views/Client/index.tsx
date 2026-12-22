import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FlagIcon } from "lucide-react";
import { useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router";
import { InvoiceSplit } from "@/components/InvoiceSplit";
import { Page } from "@/components/Shell";
import { ErrorNote } from "@/components/States";
import { Notes, TaxEffect, writtenBy } from "@/components/TaxEffect";
import { Button } from "@/components/ui/button";
import { Field, Input, Textarea } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/skeleton";
import { RulesDialog } from "@/components/RulesDialog";
import { call, useShared } from "@/lib/api";
import { date, dateTime, money } from "@/lib/format";
import type { ClientView, Message, Part, Pointer } from "@/lib/types";

/** What the US client opens from the link: the result and its proof, and two ways to answer. */
export function Client() {
  const token = useParams().token as string;
  const query = useShared(token);
  if (query.isError) {
    return (
      <Page title="Shared split">
        <ErrorNote
          title={query.error.message}
          action={<Button onClick={() => void query.refetch()}>Try again</Button>}
        >
          If someone sent it to you, ask them for a new link.
        </ErrorNote>
      </Page>
    );
  }
  if (!query.data?.result) {
    return (
      <Page title="Shared split" heading={<Skeleton className="h-7 w-56" />}>
        <Skeleton className="h-20" />
        <Skeleton className="h-96" />
      </Page>
    );
  }
  const view = query.data;
  return (
    <Page
      title={view.client}
      heading={`Invoice${view.number && ` ${view.number}`} for ${view.client}`}
      lead={
        <>
          {date(view.period[0])} to {date(view.period[1])}
          {view.is_sample && " · Sample data"}
          {view.mode === "test" && " · Checked by stand-ins, not AI"}
        </>
      }
    >
      <p className="max-w-prose text-base">
        Each block is a piece of work you paid for. Darker blocks are deducted more slowly. Choose
        one to see the proof behind it.
      </p>
      <InvoiceSplit
        view={view}
        footer={(part) => <FlagForm key={part.id} token={token} part={part} />}
      />
      {query.data.result && <TaxEffect result={query.data.result} />}
      <AskBox token={token} view={view} />
      {query.data.result && (
        <Notes result={query.data.result} by={writtenBy(query.data.result, view.mode)} />
      )}
    </Page>
  );
}

function FlagForm({ token, part }: { token: string; part: Part }) {
  const queries = useQueryClient();
  const [open, setOpen] = useState(false);
  const flag = useMutation({
    mutationFn: (note: string) => call(`/share/${token}/flag`, { part_id: part.id, note }),
    onSuccess: () => queries.invalidateQueries({ queryKey: ["share", token] }),
  });
  if (flag.isSuccess) {
    return <p role="status">Sent. The contractor sees it with this evidence, and will reply here.</p>;
  }
  if (!open) {
    return (
      <Button onClick={() => setOpen(true)}>
        <FlagIcon aria-hidden /> This looks wrong
      </Button>
    );
  }
  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        flag.mutate(String(new FormData(event.currentTarget).get("note")));
      }}
    >
      <Field id="note" label="What looks wrong?" error={flag.error?.message}>
        <Textarea id="note" name="note" maxLength={1000} autoFocus aria-describedby="note-note" />
      </Field>
      <Button type="submit" disabled={flag.isPending} className="self-start">
        {flag.isPending ? "Sending…" : "Send to the contractor"}
      </Button>
    </form>
  );
}

function AskBox({ token, view }: { token: string; view: ClientView }) {
  const queries = useQueryClient();
  const box = useRef<HTMLInputElement>(null);
  const ask = useMutation({
    mutationFn: (question: string) => call<Message>(`/share/${token}/ask`, { question }),
    onSuccess: async () => {
      if (box.current) box.current.value = "";
      await queries.invalidateQueries({ queryKey: ["share", token] });
    },
  });
  return (
    <section aria-labelledby="ask-heading" className="flex flex-col gap-4 border-t pt-8">
      <h2 id="ask-heading" className="text-base font-semibold">
        Ask about this split
      </h2>
      <form
        className="flex max-w-2xl flex-col gap-2 sm:flex-row sm:items-end"
        onSubmit={(event) => {
          event.preventDefault();
          ask.mutate(String(new FormData(event.currentTarget).get("question")));
        }}
      >
        <Field
          id="question"
          label="Your question"
          className="grow"
          error={ask.error?.message}
        >
          <Input
            ref={box}
            id="question"
            name="question"
            required
            minLength={3}
            maxLength={500}
            autoComplete="off"
            placeholder="Why is the gift card work new software?…"
          />
        </Field>
        <Button type="submit" variant="solid" disabled={ask.isPending}>
          {ask.isPending ? "Looking…" : "Ask"}
        </Button>
      </form>
      <p className="max-w-prose text-xs text-ink-3">
        Answers come only from this split and point to their source. Tax advice and anything else
        goes to the contractor, who replies here.
      </p>
      <ul aria-live="polite" className="flex max-w-2xl flex-col">
        {view.messages.map((message) => (
          <Conversation key={message.id} message={message} view={view} />
        ))}
      </ul>
    </section>
  );
}

function Conversation({ message, view }: { message: Message; view: ClientView }) {
  return (
    <li className="flex flex-col gap-1 border-t py-4">
      <p className="font-medium break-words">
        {message.kind === "flag" && message.part && `Flagged ${money(message.part.amount)}: `}
        {message.text}
      </p>
      {message.answer && <p className="text-ink-2">{message.answer}</p>}
      {message.points_to && (
        <p className="flex flex-wrap items-center gap-x-4 text-xs">
          {message.points_to.map((pointer) => (
            <Source key={pointer.kind + pointer.id} pointer={pointer} view={view} />
          ))}
        </p>
      )}
      {message.reply && <p>The contractor replied: {message.reply}</p>}
      {message.status === "open" && <p className="text-ink-2">Waiting for the contractor to reply.</p>}
      <p className="text-xs text-ink-3">{dateTime(message.at)}</p>
    </li>
  );
}

/** A link from an answer to the thing it rests on. */
function Source({ pointer, view }: { pointer: Pointer; view: ClientView }) {
  const [, setParams] = useSearchParams();
  if (pointer.kind === "rule") {
    return <RulesDialog highlight={pointer.id}>Rule {pointer.id}</RulesDialog>;
  }
  const parts = view.result?.lines.flatMap((line) => line.parts) ?? [];
  const part = parts.find((found) =>
    pointer.kind === "line" ? found.line_id === pointer.id : found.item_ids.includes(pointer.id),
  );
  const name =
    pointer.kind === "line"
      ? view.invoice.lines.find((line) => line.id === pointer.id)?.description
      : view.items.find((item) => item.id === pointer.id)?.title;
  if (!part) return <span>{name}</span>;
  return (
    <Button
      variant="link"
      className="min-h-11"
      onClick={() => setParams({ part: part.id }, { replace: true, preventScrollReset: true })}
    >
      {name}
    </Button>
  );
}
