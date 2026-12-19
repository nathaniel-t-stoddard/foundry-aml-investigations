/**
 * Client-side reading of SAR citations, matching backend/app/domain/sar.py: `[E3]`, `[E3, E5]` and
 * ranges `[E3-E9]`. Used to turn a narrative into text and exhibit tags; the server's validator stays
 * the authority on whether a narrative is acceptable.
 */
const GROUP = /\[(E\d+(?:\s*[-–]\s*E\d+)?(?:\s*,\s*E\d+(?:\s*[-–]\s*E\d+)?)*)\]/g;

export function expandGroup(inner: string): string[] {
  const out: string[] = [];
  for (const part of inner.split(",")) {
    const m = part.trim().match(/^E(\d+)(?:\s*[-–]\s*E(\d+))?$/);
    if (!m) continue;
    const a = Number(m[1]);
    const b = m[2] ? Number(m[2]) : a;
    for (let i = Math.min(a, b); i <= Math.max(a, b) && out.length < 200; i++) out.push(`E${i}`);
  }
  return out;
}

export type Segment = { kind: "text"; text: string } | { kind: "cite"; raw: string; labels: string[] };

export function segment(paragraph: string): Segment[] {
  const out: Segment[] = [];
  let last = 0;
  for (const m of paragraph.matchAll(GROUP)) {
    if (m.index > last) out.push({ kind: "text", text: paragraph.slice(last, m.index) });
    out.push({ kind: "cite", raw: m[0], labels: expandGroup(m[1] ?? "") });
    last = m.index + m[0].length;
  }
  if (last < paragraph.length) out.push({ kind: "text", text: paragraph.slice(last) });
  return out;
}

export function citedLabels(narrative: string): Set<string> {
  const out = new Set<string>();
  for (const m of narrative.matchAll(GROUP)) for (const l of expandGroup(m[1] ?? "")) out.add(l);
  return out;
}

/** Blocks split on blank lines, the same rule the validator uses (headings included). */
export function blocks(narrative: string): string[] {
  return narrative
    .replace(/\r\n/g, "\n")
    .split(/\n\s*\n/)
    .map((p) => p.trim())
    .filter(Boolean);
}

/** A heading such as "Red flags:"; the validator does not count headings as paragraphs. */
/**
 * A one-line label such as "Red flags:". A line carrying an amount or a citation is a statement, so it is
 * never a heading, however short: otherwise "Received $987,654 [E1]. Details:" would skip validation.
 */
export function isHeading(block: string): boolean {
  if (block.includes("\n") || /\$|\bUSD\b|\[E\d/.test(block)) return false;
  return block.startsWith("#") || (block.length <= 80 && block.endsWith(":"));
}

/** Dollar figures in a text with their positions, for marking amounts the validator could not ground. */
export function dollarSpans(text: string): { start: number; end: number; value: number }[] {
  const out: { start: number; end: number; value: number }[] = [];
  const re = /\$\s?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?:\s?(thousand|million|billion)\b|([kKmM])\b)?/g;
  const scale: Record<string, number> = { thousand: 1e3, million: 1e6, billion: 1e9, k: 1e3, m: 1e6 };
  for (const m of text.matchAll(re)) {
    const base = Number(`${(m[1] ?? "").replace(/,/g, "")}${m[2] ?? ""}`);
    const mult = scale[(m[3] ?? m[4] ?? "").toLowerCase()] ?? 1;
    out.push({ start: m.index, end: m.index + m[0].length, value: base * mult });
  }
  return out;
}

/** Amounts named in UNGROUNDED_AMOUNT messages ("$65,550.00 does not match ..."). */
export function ungroundedValues(messages: string[]): number[] {
  return messages.flatMap((msg) => {
    const m = msg.match(/^\$([\d,]+(?:\.\d+)?)/);
    return m ? [Number((m[1] ?? "").replace(/,/g, ""))] : [];
  });
}
