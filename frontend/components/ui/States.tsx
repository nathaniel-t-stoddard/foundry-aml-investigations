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
