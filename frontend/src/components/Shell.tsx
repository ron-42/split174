import { cn } from "cn";
import type { ReactNode } from "react";
import { Link, NavLink, Outlet } from "react-router";
import { useSession } from "@/lib/api";
import { SignIn } from "./SignIn";

const LINKS = [
  { to: "/", label: "Invoices" },
  { to: "/evals", label: "Accuracy" },
  { to: "/ops", label: "Ops" },
];

export function Shell({ open = false }: { open?: boolean }) {
  const session = useSession();
  const locked = !open && session.data?.signed_in === false;
  return (
    <div className="min-h-dvh md:pl-[220px] print:pl-0">
      <a
        href="#main"
        className="sr-only z-50 rounded-(--radius) bg-ink px-4 py-3 text-background focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
      >
        Skip to content
      </a>
      <header className="flex items-center gap-1 border-b px-4 md:fixed md:inset-y-0 md:left-0 md:w-[220px] md:flex-col md:items-stretch md:border-r md:border-b-0 md:p-4 print:hidden">
        <Link
          to="/"
          translate="no"
          className="mr-auto flex min-h-11 items-center gap-2.5 font-semibold md:mr-0 md:mb-4 md:px-2"
        >
          <span aria-hidden className="flex h-3.5 w-5 gap-px">
            <span className="tone-new_software grow-[64] rounded-[2px]" />
            <span className="tone-maintenance grow-[28] rounded-[2px]" />
          </span>
          Split174
        </Link>
        <nav aria-label="Main" className="flex md:flex-col">
          {LINKS.map((link) => (
            <NavLink
              key={link.to}
              to={link.to}
              className={({ isActive }) =>
                cn(
                  "flex min-h-11 items-center rounded-(--radius) px-2 text-ink-2 hover:text-ink sm:px-3 md:px-2",
                  isActive && "font-medium text-ink md:bg-surface",
                )
              }
            >
              {link.label}
            </NavLink>
          ))}
        </nav>
        {session.data?.mode === "test" && (
          <p className="mt-auto hidden px-2 text-xs text-ink-3 md:block">
            Test mode. Stand-in agents follow simple word rules. No AI is called.
          </p>
        )}
      </header>
      <main id="main" tabIndex={-1} className="outline-none">
        {locked ? <SignIn /> : <Outlet />}
      </main>
    </div>
  );
}

/** One page: a title, what you can do, and up to 1120px of content. */
export function Page({
  title,
  heading = title,
  lead,
  actions,
  children,
}: {
  title: string;
  heading?: ReactNode;
  lead?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="mx-auto flex max-w-[1120px] flex-col gap-8 px-4 py-6 sm:px-8 sm:py-10 print:gap-4 print:p-0">
      <title>{`${title} · Split174`}</title>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 max-w-full">
          <h1 className="text-xl font-semibold tracking-[-0.01em] break-words">{heading}</h1>
          {lead && <div className="mt-1 text-ink-2 break-words">{lead}</div>}
        </div>
        {actions && <div className="flex flex-wrap gap-2 print:hidden">{actions}</div>}
      </div>
      {children}
    </div>
  );
}
