import clsx from "clsx";
import type { ReactNode } from "react";

/** A titled working surface. `flush` drops body padding for tables that run edge to edge. */
export function Section({
  title,
  aside,
  children,
  className,
  flush = false,
  id,
}: {
  title?: ReactNode;
  aside?: ReactNode;
  children: ReactNode;
  className?: string;
  flush?: boolean;
  id?: string;
}) {
  return (
    <section className={clsx("sheet flex min-w-0 flex-col", className)} aria-labelledby={id}>
      {title ? (
        <header className="flex items-baseline justify-between gap-3 border-b border-rule px-4 py-2.5">
          <h2 id={id} className="text-[15px] font-semibold">
            {title}
          </h2>
          {aside ? <div className="text-[13px] text-muted">{aside}</div> : null}
        </header>
      ) : null}
      <div className={clsx("min-h-0 flex-1", flush ? "" : "p-4")}>{children}</div>
    </section>
  );
}
