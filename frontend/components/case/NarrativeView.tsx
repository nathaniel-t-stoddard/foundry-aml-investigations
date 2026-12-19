"use client";

import clsx from "clsx";
import type { ReactNode } from "react";
import { blocks, dollarSpans, isHeading, segment, ungroundedValues } from "@/lib/citations";
import type { ValidationIssue } from "@/lib/sar";

/** Text with amounts the validator rejected underlined. */
function MarkAmounts({ text, rejected }: { text: string; rejected: number[] }) {
  if (!rejected.length) return <>{text}</>;
  const parts: ReactNode[] = [];
  let last = 0;
  for (const s of dollarSpans(text)) {
    if (!rejected.some((v) => Math.abs(v - s.value) < 0.5)) continue;
    parts.push(text.slice(last, s.start));
    parts.push(
      <span key={s.start} className="ungrounded" title="Not found in the evidence this paragraph cites">
        {text.slice(s.start, s.end)}
      </span>,
    );
    last = s.end;
  }
  parts.push(text.slice(last));
  return <>{parts}</>;
}

/**
 * The narrative as a reader sees it: citations become exhibit tags. Pointing at a tag (pointer or
 * keyboard focus) reports its exhibits so the exhibit list can highlight them; `marked` does the
 * reverse, highlighting every tag that cites an exhibit the reader is pointing at.
 */
export function NarrativeView({
  narrative,
  issues,
  marked,
  onPoint,
  onOpen,
}: {
  narrative: string;
  issues: ValidationIssue[];
  marked: Set<string>;
  onPoint: (labels: string[] | null) => void;
  onOpen: (labels: string[]) => void;
}) {
  let n = 0;
  return (
    <div className="prose-doc space-y-4">
      {blocks(narrative).map((block, bi) => {
        if (isHeading(block)) {
          return (
            <h3 key={bi} className="pt-1 font-sans text-[14px] font-semibold text-ink-2">
              {block.replace(/^#+\s*/, "").replace(/:$/, "")}
            </h3>
          );
        }
        n += 1;
        const mine = issues.filter((i) => i.paragraph === n);
        const errors = mine.filter((i) => i.severity === "ERROR");
        const rejected = ungroundedValues(mine.filter((i) => i.code === "UNGROUNDED_AMOUNT").map((i) => i.message));
        return (
          <div key={bi} className="relative grid grid-cols-[2rem_1fr] gap-1">
            <span
              className={clsx(
                "num pt-[3px] text-right font-sans text-[12px]",
                errors.length ? "font-semibold text-risk" : "text-muted",
              )}
            >
              <span aria-hidden>{n}</span>
              <span className="sr-only">
                {`Paragraph ${n}${errors.length ? `, ${errors.length} problem${errors.length === 1 ? "" : "s"}` : ""}`}
              </span>
            </span>
            <p className={clsx("border-l-2 pl-3", errors.length ? "border-risk" : "border-transparent")}>
              {segment(block).map((s, si) =>
                s.kind === "text" ? (
                  <MarkAmounts key={si} text={s.text} rejected={rejected} />
                ) : (
                  <button
                    key={si}
                    type="button"
                    className={clsx(
                      "mx-0.5 inline-flex translate-y-[-1px] items-center rounded-[3px] border px-1 align-baseline font-sans text-[11.5px] leading-[17px] font-semibold",
                      s.labels.some((l) => marked.has(l))
                        ? "marked border-watch/40 text-ink"
                        : "border-rule bg-paper text-ink-2 hover:border-ink-2",
                    )}
                    onMouseEnter={() => onPoint(s.labels)}
                    onMouseLeave={() => onPoint(null)}
                    onFocus={() => onPoint(s.labels)}
                    onBlur={() => onPoint(null)}
                    onClick={() => onOpen(s.labels)}
                    aria-label={`Cites ${s.labels.join(", ")}`}
                  >
                    {s.labels.length > 3 ? `${s.labels[0]} +${s.labels.length - 1}` : s.labels.join(", ")}
                  </button>
                ),
              )}
            </p>
          </div>
        );
      })}
    </div>
  );
}
