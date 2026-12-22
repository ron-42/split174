import { CircleAlertIcon, CloudOffIcon } from "lucide-react";
import type { ReactNode } from "react";
import { ApiError } from "@/lib/api";
import { Button } from "./ui/button";

/** What broke, in words, and what to do next. */
export function ErrorNote({
  title,
  children,
  action,
}: {
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div role="alert" className="flex gap-3 rounded-(--radius) border-2 border-ink p-4">
      <CircleAlertIcon aria-hidden className="mt-0.5 size-4 shrink-0" />
      <div className="flex min-w-0 flex-col items-start gap-1">
        <p className="font-semibold">{title}</p>
        {children && <div className="text-ink-2">{children}</div>}
        {action && <div className="mt-2">{action}</div>}
      </div>
    </div>
  );
}

export function LoadError({ error, retry }: { error: Error; retry: () => void }) {
  // Trying again can't find something that doesn't exist.
  const missing = error instanceof ApiError && error.status === 404;
  return (
    <ErrorNote
      title={missing ? "Nothing here" : "This page couldn’t load"}
      action={!missing && <Button onClick={retry}>Try again</Button>}
    >
      {error.message}
    </ErrorNote>
  );
}

export function Empty({
  title,
  children,
  action,
}: {
  title: string;
  children: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-start gap-2 border-y py-12">
      <h2 className="text-base font-semibold">{title}</h2>
      <p className="max-w-prose text-ink-2">{children}</p>
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function Reconnecting() {
  return (
    <p role="status" className="flex items-center gap-2 font-medium">
      <CloudOffIcon aria-hidden className="size-4" />
      Connection lost. Reconnecting…
    </p>
  );
}
