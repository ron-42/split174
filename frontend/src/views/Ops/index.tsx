import { useMutation, useQueryClient } from "@tanstack/react-query";
import { TriangleAlertIcon } from "lucide-react";
import type { ReactNode } from "react";
import { Link, useSearchParams } from "react-router";
import { Page } from "@/components/Shell";
import { BucketName } from "@/components/SplitBar";
import { Empty, LoadError } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Field, Textarea } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { call, useInbox, useOps } from "@/lib/api";
import { STEP_LABEL, cost, count, dateTime, money, percent } from "@/lib/format";
import type { InboxItem, OpsView } from "@/lib/types";

export function Ops() {
  const [params, setParams] = useSearchParams();
  const ops = useOps();
  const open = ops.data?.inbox_open ?? 0;
  return (
    <Page title="Ops">
      <Tabs
        value={params.get("tab") === "inbox" ? "inbox" : "health"}
        onValueChange={(tab) => setParams(tab === "inbox" ? { tab } : {}, { replace: true })}
      >
        <TabsList aria-label="Ops">
          <TabsTrigger value="health">Health</TabsTrigger>
          <TabsTrigger value="inbox">Inbox{open > 0 && ` (${open})`}</TabsTrigger>
        </TabsList>
        <TabsContent value="health" className="pt-8">
          {ops.isPending && <Skeleton className="h-96" />}
          {ops.isError && <LoadError error={ops.error} retry={() => void ops.refetch()} />}
          {ops.data && <Health ops={ops.data} />}
        </TabsContent>
        <TabsContent value="inbox" className="pt-8">
          <Inbox />
        </TabsContent>
      </Tabs>
    </Page>
  );
}

const NONE = "No data yet";
const seconds = (value: number | null) => (value === null ? NONE : `${value.toFixed(1)} s`);

function Health({ ops }: { ops: OpsView }) {
  const { runs, health } = ops;
  return (
    <div className="flex flex-col gap-10">
      {ops.alerts.map((alert) => (
        <div key={alert.name} role="alert" className="flex gap-3 rounded-(--radius) border-2 border-ink p-4">
          <TriangleAlertIcon aria-hidden className="mt-0.5 size-4 shrink-0" />
          <div className="flex flex-col gap-1">
            <p className="font-semibold">
              {alert.name}. {alert.what}
            </p>
            <p className="text-ink-2">{alert.effect}</p>
            <p>First check: {alert.check}</p>
          </div>
        </div>
      ))}
      <section className="flex flex-col gap-1">
        <h2 className="text-xs font-medium text-ink-3">Runs that finished without failing</h2>
        <p className="text-3xl font-semibold tracking-[-0.02em]">
          {ops.success_rate === null ? NONE : percent(ops.success_rate, 1)}
        </p>
        <p className="text-ink-2">
          {count(runs.done, "run")} finished, {runs.failed} failed, {runs.waiting_for_review} waiting
          for an answer.
          {ops.mode === "test" && " These are test runs with stand-ins, not real use."}
        </p>
      </section>
      <dl className="grid gap-x-10 border-t sm:grid-cols-2">
        <Fact name="Running now">{health.running}</Fact>
        <Fact name="Waiting in line">{health.waiting}</Fact>
        <Fact name="Working time, median">{seconds(ops.seconds_median)}</Fact>
        <Fact name="Working time, slowest 5%">{seconds(ops.seconds_p95)}</Fact>
        <Fact name="Cost per invoice">
          {ops.cost_per_invoice === null
            ? NONE
            : ops.mode === "test"
              ? "No AI cost in test mode"
              : cost(ops.cost_per_invoice)}
        </Fact>
        <Fact name="Disagreements between checks">
          {ops.checked_twice ? `${ops.disagreed} in ${ops.checked_twice} second checks` : NONE}
        </Fact>
      </dl>
      <Agents ops={ops} />
      <Failures ops={ops} />
    </div>
  );
}

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="flex min-h-11 items-center justify-between gap-4 border-b">
      <dt className="text-ink-2">{name}</dt>
      <dd className="text-right font-medium">{children}</dd>
    </div>
  );
}

function Agents({ ops }: { ops: OpsView }) {
  const number = (value: number) => value.toLocaleString("en-US");
  if (ops.agents.length === 0) return null;
  return (
    <section>
      <h2 className="pb-3 text-base font-semibold">
        Tokens per agent{ops.mode === "test" && ", estimated in test mode"}
      </h2>
      <div className="overflow-x-auto" role="region" aria-label="Tokens per agent" tabIndex={0}>
        <table className="w-full min-w-[560px] text-right">
          <thead>
            <tr className="text-xs text-ink-3 *:pb-2 *:font-medium">
              <th className="text-left">Agent</th>
              <th>Calls</th>
              <th>Failed</th>
              <th>Input</th>
              <th>Cached</th>
              <th>Output</th>
            </tr>
          </thead>
          <tbody>
            {ops.agents.map((agent) => (
              <tr key={agent.agent + agent.model} className="border-t *:py-2.5">
                <td className="text-left">
                  <span className="capitalize">{agent.agent}</span>{" "}
                  <span className="text-ink-3">{agent.model}</span>
                </td>
                <td>{number(agent.calls)}</td>
                <td>{number(agent.failed)}</td>
                <td>{number(agent.input)}</td>
                <td>{number(agent.cache_read)}</td>
                <td>{number(agent.output)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Failures({ ops }: { ops: OpsView }) {
  return (
    <section>
      <h2 className="pb-3 text-base font-semibold">Last failures</h2>
      {ops.failures.length === 0 && <p className="text-ink-2">None.</p>}
      <ul className={ops.failures.length ? "border-t" : ""}>
        {ops.failures.map((failure) => (
          <li key={failure.id} className="border-b">
            <Link to={`/c/${failure.id}/run`} className="block py-3 hover:bg-surface">
              <span className="block font-medium">{failure.text}</span>
              <span className="block text-ink-2">{failure.next}</span>
              <span className="block text-xs text-ink-3">
                {failure.step && `${STEP_LABEL[failure.step]} · `}
                {dateTime(failure.finished_at)}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Inbox() {
  const query = useInbox();
  if (query.isPending) return <Skeleton className="h-64" />;
  if (query.isError) return <LoadError error={query.error} retry={() => void query.refetch()} />;
  if (query.data.length === 0) {
    return (
      <Empty title="No messages">
        When a client asks a question the split can’t answer, or flags a part, it shows up here.
      </Empty>
    );
  }
  const rank = (item: InboxItem) => (item.status === "open" ? 0 : 1);
  return (
    <ul className="border-t">
      {query.data
        .toSorted((a, b) => rank(a) - rank(b))
        .map((item) => (
          <InboxRow key={item.id} item={item} />
        ))}
    </ul>
  );
}

const STATE = { open: "Waiting for you", answered: "Answered from the split", replied: "Replied" };

function InboxRow({ item }: { item: InboxItem }) {
  const queries = useQueryClient();
  const reply = useMutation({
    mutationFn: (text: string) => call(`/inbox/${item.id}/reply`, { reply: text }),
    onSuccess: async () => {
      await queries.invalidateQueries({ queryKey: ["inbox"] });
      await queries.invalidateQueries({ queryKey: ["ops"] });
    },
  });
  return (
    <li className="grid gap-x-10 gap-y-3 border-b py-5 lg:grid-cols-2">
      <div className="flex min-w-0 flex-col gap-1">
        <p className="text-xs text-ink-3">
          {item.client} · {dateTime(item.at)} · {STATE[item.status]}
        </p>
        <p className="font-medium break-words">{item.text}</p>
        {item.part && (
          <Link
            to={`/c/${item.case_id}?part=${item.part.id}`}
            className="flex min-h-11 items-center gap-3 underline decoration-control underline-offset-4 hover:decoration-ink"
          >
            {money(item.part.amount)} <BucketName bucket={item.part.bucket} /> See the evidence
          </Link>
        )}
        {item.answer && <p className="text-ink-2">{item.answer}</p>}
        {item.reply && <p>You replied: {item.reply}</p>}
      </div>
      {item.status === "open" && (
        <form
          className="flex flex-col gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            reply.mutate(String(new FormData(event.currentTarget).get("reply")));
          }}
        >
          <Field id={`reply-${item.id}`} label="Your reply" error={reply.error?.message}>
            <Textarea id={`reply-${item.id}`} name="reply" required maxLength={2000} className="min-h-20" />
          </Field>
          <Button type="submit" disabled={reply.isPending} className="self-start">
            {reply.isPending ? "Sending…" : "Send reply"}
          </Button>
        </form>
      )}
    </li>
  );
}
