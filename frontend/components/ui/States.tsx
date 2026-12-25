import type { ReactNode } from "react";
import { ApiError } from "@/lib/api";

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 px-1 py-6 text-sm text-muted" role="status">
      <span className="inline-block size-2.5 animate-pulse rounded-full bg-muted/50" />
      {label}…
    </div>
  );
}

/**
 * Loading state that reserves about a screenful, so what sits below it (a detail pane stacked under a list on
 * narrow screens, the next section, the footer) does not jump when the rows arrive (layout shift). For the
 * scrolling lists beside a detail pane (alert queue, screening hits, record pairs) it is exactly the loaded
 * height, the `max-h-[calc(100dvh-15rem)]` of their scroll box: keep the two in step.
 */
export function ListLoading({ label }: { label?: string }) {
  return (
    <div className="h-[calc(100dvh-15rem)]">
      <Loading label={label} />
    </div>
  );
}

/**
 * Inline stand-in for a value that is still loading, roughly `ch` characters wide. Summary sentences render
 * whole with these in place of their figures, so the text wraps the same way before and after the data
 * arrives and nothing below it moves (layout shift).
 */
export function Pending({ ch = 3 }: { ch?: number }) {
  return (
    <span
      aria-hidden
      className="inline-block h-[0.8em] rounded-[2px] bg-muted/20 align-[-0.05em] motion-safe:animate-pulse"
      style={{ width: `${ch}ch` }}
    />
  );
}

export function errorMessage(error: unknown): string {
  return error instanceof ApiError
    ? error.status === 0 || error.status >= 500
      ? "The Ontology API is not responding. Check that the api service is running."
      : error.message
    : error instanceof TypeError
      ? "Cannot reach the Ontology API. Start the stack with `docker compose up` and reload."
      : error instanceof Error
        ? error.message
        : "Something went wrong.";
}

export function ErrorState({ error }: { error: unknown }) {
  return (
    <div className="rounded-[4px] border border-risk/35 bg-risk-wash px-3 py-2.5 text-sm text-risk" role="alert">
      {errorMessage(error)}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="px-1 py-6 text-sm text-muted">{children}</div>;
}
