import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import { useDeferredValue, useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { Page } from "@/components/Shell";
import { ErrorNote, LoadError } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/skeleton";
import { call, useSample, useSession } from "@/lib/api";
import { date, hours, money } from "@/lib/format";
import type { NewCase, Preview } from "@/lib/types";

const EMPTY: NewCase = {
  client: "",
  number: "",
  invoice_csv: "",
  timelog_csv: "",
  repo: "",
  github_username: "",
  date_from: "",
  date_to: "",
  work_country: "",
  software_use: "own_use",
  software_use_is_assumption: false,
  release_mode: "tags",
  release_dates: [],
  tax_rate: "0.21",
};

export function New() {
  const sample = useSample();
  return (
    <Page
      title="New split"
      lead="Add the invoice, the hours behind it, and the repo where the work happened."
    >
      {sample.isPending && (
        <div className="grid gap-10 lg:grid-cols-2">
          <Skeleton className="h-[640px]" />
          <Skeleton className="h-80" />
        </div>
      )}
      {sample.isError && <LoadError error={sample.error} retry={() => void sample.refetch()} />}
      {sample.data && <SplitForm sample={sample.data} />}
    </Page>
  );
}

function toBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1] ?? "");
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

function SplitForm({ sample }: { sample: NewCase }) {
  const navigate = useNavigate();
  const live = useSession().data?.mode === "live";
  const [form, setForm] = useState(sample);
  const [pdf, setPdf] = useState<File | null>(null);
  const isSample = form.repo === sample.repo;
  const [taxPercent, setTaxPercent] = useState(String(Number(sample.tax_rate) * 100));
  const set = <K extends keyof NewCase>(key: K, value: NewCase[K]) =>
    setForm((old) => ({ ...old, [key]: value }));
  const text = (key: "client" | "number" | "repo" | "github_username" | "date_from" | "date_to" | "work_country") => ({
    id: key,
    name: key,
    value: form[key],
    onChange: (event: { target: { value: string } }) => set(key, event.target.value),
  });
  const readInto = (key: "invoice_csv" | "timelog_csv") => async (file: File | undefined) => {
    if (!file) return;
    // Their own file must never be mixed with the sample's repo, client or hours.
    if (isSample) setForm(EMPTY);
    if (key === "invoice_csv" && file.name.toLowerCase().endsWith(".pdf")) return setPdf(file);
    if (key === "invoice_csv") setPdf(null);
    set(key, await file.text());
  };

  // Closing or reloading the tab would lose what they typed.
  const edited = form !== sample || pdf !== null;
  useEffect(() => {
    if (!edited) return;
    const ask = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", ask);
    return () => window.removeEventListener("beforeunload", ask);
  }, [edited]);

  const files = useDeferredValue({
    invoice_csv: form.invoice_csv,
    timelog_csv: form.timelog_csv,
  });
  const preview = useQuery({
    queryKey: ["preview", files],
    queryFn: () => call<Preview>("/preview", files),
    placeholderData: keepPreviousData,
    staleTime: Infinity,
  });

  const start = useMutation({
    mutationFn: async () => {
      const body = {
        ...form,
        tax_rate: String(Number(taxPercent) / 100),
        invoice_pdf: pdf ? await toBase64(pdf) : null,
      };
      const { id } = await call<{ id: string }>("/cases", body);
      await call(`/cases/${id}/run`, {});
      return id;
    },
    onSuccess: (id) => navigate(`/c/${id}/run`),
  });
  return (
    <form
      className="grid gap-10 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]"
      onSubmit={(event) => {
        event.preventDefault();
        start.mutate();
      }}
    >
      <div className="flex min-w-0 flex-col gap-6">
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-(--radius) bg-surface py-1 pr-1 pl-4">
          <p>{isSample ? "Filled in with sample data. Nothing here is real." : "Your own data"}</p>
          <Button
            variant="ghost"
            onClick={() => {
              setForm(isSample ? EMPTY : sample);
              setPdf(null);
            }}
          >
            {isSample ? "Clear it" : "Use the sample"}
          </Button>
        </div>

        <CsvField
          id="invoice_csv"
          label="Invoice"
          hint={`Columns: description, hours, rate, amount.${live ? " A PDF works too." : ""}`}
          error={pdf || !form.invoice_csv ? null : preview.data?.invoice_error}
          accept={live ? ".csv,.pdf" : ".csv"}
          value={form.invoice_csv}
          onText={(value) => set("invoice_csv", value)}
          onFile={readInto("invoice_csv")}
          replacedBy={pdf && `${pdf.name} will be read when you start.`}
          onRemove={() => setPdf(null)}
        />
        <CsvField
          id="timelog_csv"
          label="Time log"
          hint="Columns: date, hours, description. Mention pull requests like #41 in a refs column."
          error={form.timelog_csv ? preview.data?.timelog_error : null}
          accept=".csv"
          value={form.timelog_csv}
          onText={(value) => set("timelog_csv", value)}
          onFile={readInto("timelog_csv")}
        />

        <div className="grid gap-4 sm:grid-cols-2">
          <Field id="repo" label="Public GitHub repo">
            <Input {...text("repo")} required placeholder="owner/name…" autoComplete="off" spellCheck={false} />
          </Field>
          <Field id="github_username" label="Your GitHub username">
            <Input {...text("github_username")} required autoComplete="off" spellCheck={false} />
          </Field>
          <Field id="date_from" label="Work from">
            <Input {...text("date_from")} type="date" required />
          </Field>
          <Field id="date_to" label="Work to">
            <Input {...text("date_to")} type="date" required />
          </Field>
          <Field id="client" label="Client">
            <Input {...text("client")} autoComplete="off" />
          </Field>
          <Field id="number" label="Invoice number">
            <Input {...text("number")} autoComplete="off" />
          </Field>
          <Field id="work_country" label="Country you worked from" hint="Outside the US">
            <Input {...text("work_country")} required autoComplete="country-name" />
          </Field>
          <Field id="tax_rate" label="Client’s tax rate, %" hint="21% for most US companies">
            <Input
              id="tax_rate"
              type="number"
              inputMode="decimal"
              min="0"
              max="100"
              step="any"
              required
              value={taxPercent}
              onChange={(event) => setTaxPercent(event.target.value)}
            />
          </Field>
          <Field
            id="software_use"
            label="What the client does with it"
            hint="It decides when the software counts as released"
          >
            <Select
              id="software_use"
              value={form.software_use_is_assumption ? "unsure" : form.software_use}
              onChange={(event) => {
                const picked = event.target.value;
                set("software_use_is_assumption", picked === "unsure");
                set("software_use", picked === "sold_or_licensed" ? picked : "own_use");
              }}
            >
              <option value="own_use">Runs its own business on it</option>
              <option value="sold_or_licensed">Sells or licenses it</option>
              <option value="unsure">Not sure, or it’s a SaaS product</option>
            </Select>
          </Field>
          <Field id="release_mode" label="How releases happen">
            <Select
              id="release_mode"
              value={form.release_mode}
              onChange={(event) =>
                set("release_mode", event.target.value as NewCase["release_mode"])
              }
            >
              <option value="tags">Version tags in the repo</option>
              <option value="deploy_on_merge">Every merge goes live</option>
              <option value="manual_dates">I’ll list the dates</option>
            </Select>
          </Field>
          {form.release_mode === "manual_dates" && (
            <Field
              id="release_dates"
              label="Release dates"
              hint="Like 2026-11-17, with commas between"
              className="sm:col-span-2"
            >
              <Input
                id="release_dates"
                required
                autoComplete="off"
                defaultValue={form.release_dates.join(", ")}
                onChange={(event) =>
                  set("release_dates", event.target.value.split(/[\s,]+/).filter(Boolean))
                }
              />
            </Field>
          )}
        </div>
        {start.isError && <ErrorNote title="Not started">{start.error.message}</ErrorNote>}
        <Button type="submit" variant="solid" disabled={start.isPending} className="self-start">
          {start.isPending ? "Starting…" : "Start split"}
        </Button>
      </div>
      <Parsed preview={preview.data} pdf={pdf?.name ?? null} />
    </form>
  );
}

function CsvField({
  id,
  label,
  hint,
  error,
  accept,
  value,
  onText,
  onFile,
  replacedBy,
  onRemove,
}: {
  id: string;
  label: string;
  hint: string;
  error?: string | null;
  accept: string;
  value: string;
  onText: (value: string) => void;
  onFile: (file: File | undefined) => void;
  replacedBy?: string | null;
  onRemove?: () => void;
}) {
  return (
    <Field
      id={id}
      label={label}
      hint={hint}
      error={error}
      aside={
      <label className="flex -mb-2.5 min-h-11 cursor-pointer items-center text-sm underline decoration-control underline-offset-4 hover:decoration-ink has-focus-visible:outline-2 has-focus-visible:outline-ink">
        Choose a file
        <input
          type="file"
          accept={accept}
          aria-label={`Choose a file for the ${label.toLowerCase()}`}
          className="sr-only"
          onChange={(event) => {
            onFile(event.target.files?.[0]);
            event.target.value = "";
          }}
        />
      </label>
      }
    >
      {replacedBy ? (
        <div className="flex items-center justify-between rounded-(--radius) border border-control py-1 pr-1 pl-3">
          <span className="min-w-0 truncate">{replacedBy}</span>
          <Button variant="ghost" onClick={onRemove}>
            Remove
          </Button>
        </div>
      ) : (
        <Textarea
          id={id}
          name={id}
          required
          spellCheck={false}
          value={value}
          onChange={(event) => onText(event.target.value)}
          aria-invalid={Boolean(error) || undefined}
          aria-describedby={`${id}-note`}
          className="font-mono text-xs"
        />
      )}
    </Field>
  );
}

/** What the app understood, updated on every change, before anything starts. */
function Parsed({ preview, pdf }: { preview: Preview | undefined; pdf: string | null }) {
  const logged = (preview?.entries ?? []).reduce((sum, entry) => sum + Number(entry.hours), 0);
  return (
    <section aria-labelledby="parsed" className="flex min-w-0 flex-col gap-6 lg:border-l lg:pl-10">
      <div>
        <h2 id="parsed" className="text-xs font-medium text-ink-3">
          What we read
        </h2>
        <p className="text-3xl font-semibold tracking-[-0.02em]">
          {pdf ? "From the PDF" : preview?.invoice ? money(preview.invoice.total) : "Nothing yet"}
        </p>
      </div>
      {!pdf && preview?.invoice && (
        <ul className="border-t">
          {preview.invoice.lines.map((line) => (
            <li key={line.id} className="flex min-h-11 items-center justify-between gap-4 border-b">
              <span className="min-w-0 truncate">{line.description}</span>
              <span className="shrink-0">
                {line.hours && <span className="mr-4 text-ink-3">{Number(line.hours)} h</span>}
                {money(line.amount)}
              </span>
            </li>
          ))}
        </ul>
      )}
      {!pdf &&
        preview?.problems.map((problem) => (
          <p key={problem} className="font-medium">
            {problem} You’ll be asked about it.
          </p>
        ))}
      {preview && preview.entries.length > 0 && (
        <div>
          <h3 className="flex justify-between pb-2 font-semibold">
            Time log <span>{hours(logged)}</span>
          </h3>
          <ul className="border-t">
            {preview.entries.map((entry) => (
              <li key={entry.id} className="grid min-h-11 grid-cols-[1fr_auto] items-center gap-4 border-b py-1">
                <span className="min-w-0">
                  <span className="block truncate">{entry.description}</span>
                  <span className="block text-xs text-ink-3">
                    {date(entry.date)}
                    {entry.worked_in_us && " · In the US, left out"}
                  </span>
                </span>
                <span className="text-ink-2">{Number(entry.hours)} h</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
