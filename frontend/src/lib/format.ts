import type { Bucket, CaseStatus, VerdictBucket } from "./types";

export const BUCKET_LABEL: Record<Bucket, string> = {
  new_software: "New software",
  maintenance: "Maintenance",
  other: "Other",
  needs_review: "Needs review",
  us_work: "Worked in the US",
};

export const BUCKET_NOTE: Record<Bucket, string> = {
  new_software: "Deducted over 15 years",
  maintenance: "Deducted this year",
  other: "Deducted this year",
  needs_review: "Treated as new software until decided",
  us_work: "Different rules apply, left out",
};

export const STATUS_LABEL: Record<CaseStatus, string> = {
  draft: "Not started",
  queued: "Waiting in line",
  running: "Reading the work",
  needs_review: "Needs your answers",
  finalizing: "Finishing",
  done: "Approved",
  failed: "Failed",
  cancelled: "Cancelled",
  interrupted: "Interrupted",
};

export const STEP_LABEL: Record<string, string> = {
  read_invoice: "Reading the invoice",
  ingest_github: "Reading pull requests",
  release_check: "Checking what was already released",
  match_work: "Matching hours to work",
  classify: "Sorting each piece of work",
  blind_check: "Checking the costly ones a second time",
  reconcile: "Comparing both checks",
  contractor_review: "Reading your answers",
  allocate: "Splitting every dollar",
  tax_calc: "Working out the deduction",
  write_summary: "Writing the summary",
};

export const toBucket = (bucket: VerdictBucket): Bucket =>
  bucket === "unclear" ? "needs_review" : bucket;

const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const wholeDollars = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});
const smallDollars = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 4,
});
const day = new Intl.DateTimeFormat(undefined, {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});
const localDay = new Intl.DateTimeFormat(undefined, { dateStyle: "medium" });
const moment = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

export const money = (amount: string) => dollars.format(Number(amount));
/** An invoice that is mostly credits can raise this year's tax. Never "-$5 less". */
export const taxChange = (effect: string) => ({
  word: Number(effect) < 0 ? "More" : "Less",
  amount: money(effect.replace("-", "")),
});
/** For labels inside bars, where cents only show when there are some. */
export const shortMoney = (amount: string) =>
  Number(amount) % 1 === 0 ? wholeDollars.format(Number(amount)) : money(amount);
export const cost = (amount: string) => smallDollars.format(Number(amount));
export const date = (iso: string) => day.format(new Date(`${iso.slice(0, 10)}T00:00:00Z`));
/** The reader's own day, for a moment in time. `date` is for plain calendar dates. */
export const dayOf = (iso: string) => localDay.format(new Date(iso));
export const dateTime = (iso: string) => moment.format(new Date(iso));
export const percent = (share: number, digits = 0) =>
  new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: digits }).format(share);

export function hours(value: string | number): string {
  const amount = Number(value);
  return `${amount} ${amount === 1 ? "hour" : "hours"}`;
}

export function count(amount: number, thing: string): string {
  return `${amount} ${thing}${amount === 1 ? "" : "s"}`;
}

export function clock(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}
