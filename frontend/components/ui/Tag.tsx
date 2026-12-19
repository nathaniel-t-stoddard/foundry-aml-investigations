import clsx from "clsx";
import { labelOf, type Tone, toneOf } from "@/lib/labels";

const TONE_CLASS: Record<Tone, string> = {
  risk: "border-risk/30 bg-risk-wash text-risk",
  watch: "border-watch/30 bg-watch-wash text-watch",
  clear: "border-clear/30 bg-clear-wash text-clear",
  neutral: "border-rule bg-sheet text-ink-2",
  done: "border-transparent bg-rule-soft text-ink-2",
};

/** A status word in its tone. The word is always shown, so color is never the only signal. */
export function Tag({
  value,
  tone,
  label,
  className,
}: {
  value?: string | null;
  tone?: Tone;
  label?: string;
  className?: string;
}) {
  return (
    <span
      className={clsx(
        "inline-flex items-center rounded-[3px] border px-1.5 py-px text-[12.5px] leading-[18px] font-medium whitespace-nowrap",
        TONE_CLASS[tone ?? toneOf(value)],
        className,
      )}
    >
      {label ?? labelOf(value)}
    </span>
  );
}
