import clsx from "clsx";

/** A 0-1 score as a number and a short bar; the number carries the meaning, the bar the comparison. */
export function ScoreBar({ value, className }: { value: number | null | undefined; className?: string }) {
  const v = Math.max(0, Math.min(1, value ?? 0));
  const tone = v >= 0.7 ? "bg-risk" : v >= 0.35 ? "bg-watch" : "bg-muted/60";
  return (
    <span className={clsx("inline-flex items-center gap-2", className)}>
      <span className="num w-9 text-right text-[13.5px]">
        {value === null || value === undefined ? "–" : v.toFixed(2)}
      </span>
      <span className="h-1.5 w-14 rounded-full bg-rule-soft" aria-hidden>
        <span className={clsx("block h-full rounded-full", tone)} style={{ width: `${v * 100}%` }} />
      </span>
    </span>
  );
}
