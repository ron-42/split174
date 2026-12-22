import { useQuery } from "@tanstack/react-query";
import type {
  CaseRow,
  CaseView,
  ClientView,
  Evals,
  InboxItem,
  Mode,
  NewCase,
  OpsView,
  Rules,
} from "./types";
import type { CaseEvent } from "./events";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly detail?: unknown,
  ) {
    super(message);
  }
}

function explain(status: number, detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const [first] = detail as { loc: (string | number)[]; msg: string; type: string }[];
    const field = String(first.loc.findLast((part) => typeof part === "string"));
    const name = field.charAt(0).toUpperCase() + field.slice(1).replaceAll("_", " ");
    if (first.type.startsWith("date_")) return `${name}: write each date like 2026-11-17.`;
    const reason = first.msg.replace(/^Value error, /, "");
    return `${name}: ${reason.charAt(0).toLowerCase()}${reason.slice(1)}.`;
  }
  if (detail && typeof detail === "object" && "message" in detail) return String(detail.message);
  if (status >= 500) return "The server isn’t answering. Wait a moment, then try again.";
  return `The server answered with an error (${status}).`;
}

/** GET without a body, POST with one. */
export async function call<T>(path: string, body?: unknown): Promise<T> {
  let reply: Response;
  try {
    reply = await fetch(`/api${path}`, {
      method: body === undefined ? "GET" : "POST",
      headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "You seem to be offline. Check your connection, then try again.");
  }
  const data = await reply.json().catch(() => null);
  if (!reply.ok) throw new ApiError(reply.status, explain(reply.status, data?.detail), data?.detail);
  return data as T;
}

export const useSession = () =>
  useQuery({
    queryKey: ["session"],
    queryFn: () => call<{ mode: Mode; signed_in: boolean }>("/session"),
    staleTime: 60_000,
  });

export const useCases = () =>
  useQuery({ queryKey: ["cases"], queryFn: () => call<CaseRow[]>("/cases"), refetchInterval: 5000 });

export const useCase = (id: string) =>
  useQuery({
    queryKey: ["case", id],
    queryFn: () => call<CaseView>(`/cases/${id}`),
    // Events carry the news while a case runs. The place in line has no event of its own.
    refetchInterval: (query) => (query.state.data?.status === "queued" ? 2000 : false),
  });

export const useShared = (token: string) =>
  useQuery({
    queryKey: ["share", token],
    queryFn: () => call<ClientView>(`/share/${token}`),
    // Someone waiting for a reply should see it arrive.
    refetchInterval: (query) =>
      query.state.data?.messages.some((message) => message.status === "open") ? 10_000 : false,
  });

export const useRules = () =>
  useQuery({ queryKey: ["rules"], queryFn: () => call<Rules>("/rules"), staleTime: Infinity });

export const useSample = () =>
  useQuery({
    queryKey: ["sample"],
    queryFn: () => call<NewCase>("/sample"),
    staleTime: Infinity,
  });

export const useEvals = () =>
  useQuery({ queryKey: ["evals"], queryFn: () => call<Evals>("/evals/latest") });

export const useOps = () =>
  useQuery({ queryKey: ["ops"], queryFn: () => call<OpsView>("/ops"), refetchInterval: 5000 });

export const useInbox = () =>
  useQuery({
    queryKey: ["inbox"],
    queryFn: () => call<InboxItem[]>("/inbox"),
    refetchInterval: 5000,
  });

export type Recorded = {
  at: string;
  mode: Mode;
  models: string[];
  cost: string;
  seconds: number;
  events: CaseEvent[];
  view: ClientView;
};

export const useDemo = () =>
  useQuery({
    queryKey: ["demo"],
    queryFn: () => call<Recorded>("/demo"),
    staleTime: Infinity,
  });
