/** The shapes the API sends. Money and hours are strings, so nothing is rounded on the way. */

export const BUCKETS = ["new_software", "maintenance", "other", "needs_review", "us_work"] as const;
export type Bucket = (typeof BUCKETS)[number];
export type VerdictBucket = "new_software" | "maintenance" | "other" | "unclear";
export type Totals = Record<Bucket, string>;
export type Mode = "live" | "test";

export type CaseStatus =
  | "draft"
  | "queued"
  | "running"
  | "needs_review"
  | "finalizing"
  | "done"
  | "failed"
  | "cancelled"
  | "interrupted";

export type CaseRow = {
  id: string;
  status: CaseStatus;
  mode: Mode;
  is_sample: boolean;
  client: string;
  number: string;
  amount: string;
  totals: Totals | null;
  updated_at: string;
};

export type Entry = {
  id: string;
  date: string;
  hours: string;
  description: string;
  worked_in_us: boolean;
};

export type Quote = { source: string; before: string; quote: string; after: string };

export type Verdict = {
  bucket: VerdictBucket;
  rule_id: string;
  reason: string;
  evidence: Quote[];
  confidence: "high" | "low";
};

export type Release = {
  state: "released" | "not_released" | "mixed" | "unknown";
  reason: string;
  proof: { commit: string; date: string; released_in: string[] }[];
};

export type WorkItem = {
  id: string;
  kind: "pr" | "time_entry";
  title: string;
  body: string;
  url: string;
  bucket: VerdictBucket;
  decided_by: "agent" | "agreement" | "release_check" | "contractor" | "failed" | "nobody";
  reason: string;
  rule_id: string | null;
  disagreed: boolean;
  mixed: boolean;
  release: Release | null;
  statement_only: boolean;
  classifier: Verdict | null;
  checker: Verdict | null;
};

export type Part = {
  id: string;
  line_id: string;
  entry_id: string | null;
  item_ids: string[];
  bucket: Bucket;
  hours: string | null;
  amount: string;
};

export type InvoiceLine = {
  id: string;
  description: string;
  hours: string | null;
  rate: string | null;
  amount: string;
};

export type Result = {
  lines: (InvoiceLine & { parts: Part[] })[];
  totals: Totals;
  tax: {
    deduction_split: string;
    deduction_all_new: string;
    difference: string;
    tax_effect: string;
  };
  tax_rate: string;
  rules_used: string[];
  assumptions: string[];
  open_points: string[];
  summary: { text: string; by: string };
};

export type Question = {
  id: string;
  kind: "bucket" | "hours_split" | "invoice" | "line_bucket" | "entry_line";
  item_id: string;
  text: string;
  choices: { id: string; label: string }[];
  hours: string | null;
  parts: { id: string; label: string }[];
};

export type Answer = { choice: string; hours: Record<string, string> };

/** What both the contractor and the client can see. */
export type SharedView = CaseRow & {
  period: [string, string];
  repo: string;
  work_country: string;
  invoice: { number: string; client: string; lines: InvoiceLine[]; total: string };
  entries: Entry[];
  items: WorkItem[];
  result: Result | null;
};

export type Failure = { cause: string; text: string; next: string; step?: string | null };

export type CaseView = SharedView & {
  error: Failure | null;
  place_in_line: number | null;
  questions: Question[];
  answers: Record<string, Answer>;
  preview: Totals | null;
  cost: string;
  seconds: number;
  share_token: string | null;
};

export type Pointer = { kind: "line" | "item" | "rule"; id: string };

export type Message = {
  id: number;
  kind: "question" | "flag";
  text: string;
  answer: string | null;
  points_to: Pointer[] | null;
  part: Part | null;
  status: "open" | "answered" | "replied";
  reply: string | null;
  at: string;
};

export type ClientView = SharedView & { messages: Message[] };

export type Rules = {
  notice_url: string;
  rules: { id: string; text: string; bucket: VerdictBucket; source: string | null; note: string }[];
};

export type Score = {
  right: number;
  total: number;
  dangerous: number;
  could_be_dangerous: number;
  decided: number;
  per_bucket: Record<VerdictBucket, { right: number; total: number }>;
};

export type PackSide = Score & {
  input_tokens: number;
  median_input_tokens: number;
  cached_tokens: number;
};

export type Evals =
  | { available: false }
  | {
      available: true;
      at: string;
      split: string;
      models: string[];
      runs: number;
      app: Score;
      classifier_alone: Score;
      title_says_fix: Score;
      same_across_runs: { same: number; total: number };
      quotes_rejected: number;
      failed_checks: number;
      checks: number;
      cost_per_item: number;
      seconds_per_item: number;
      invoice: { cost: string; seconds: number; at: string } | null;
      packs: {
        full: PackSide;
        small: PackSide;
        total_reduction: number | null;
        median_reduction: number | null;
        ships: boolean;
      } | null;
      wrong: {
        title: string;
        url: string;
        label: VerdictBucket;
        final: VerdictBucket;
        reason: string;
        dangerous: boolean;
      }[];
    };

export type OpsView = {
  mode: Mode;
  health: { running: number; waiting: number };
  alerts: { name: string; what: string; effect: string; check: string }[];
  runs: { total: number; done: number; failed: number; waiting_for_review: number };
  success_rate: number | null;
  seconds_median: number | null;
  seconds_p95: number | null;
  cost_per_invoice: string | null;
  agents: {
    agent: string;
    model: string;
    calls: number;
    failed: number;
    input: number;
    output: number;
    cache_read: number;
    cache_write: number;
  }[];
  checked_twice: number;
  disagreed: number;
  failures: { id: string; finished_at: string; text: string; next: string; step: string | null }[];
  inbox_open: number;
};

export type InboxItem = Message & { case_id: string; client: string };

export type NewCase = {
  client: string;
  number: string;
  invoice_csv: string;
  timelog_csv: string;
  repo: string;
  github_username: string;
  date_from: string;
  date_to: string;
  work_country: string;
  software_use: "own_use" | "sold_or_licensed";
  software_use_is_assumption: boolean;
  release_mode: "tags" | "deploy_on_merge" | "manual_dates";
  release_dates: string[];
  tax_rate: string;
};

export type Preview = {
  invoice: { lines: InvoiceLine[]; total: string } | null;
  invoice_error: string | null;
  problems: string[];
  entries: Entry[];
  timelog_error: string | null;
};
