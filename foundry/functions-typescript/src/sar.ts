/**
 * SAR narrative rules shared by the Ontology emulator (Python, backend/app/domain/sar.py) and these
 * Functions. Both are tested against foundry/ontology/test-vectors/sar.json.
 *
 * A narrative is plain text. Paragraphs are separated by blank lines; a short line ending in ':' or
 * starting with '#' is a heading. Evidence is cited inline by its label within the case: [E3],
 * [E3, E7] or a range [E3-E9].
 */

export interface EvidenceRef {
  label: string; // E1, E2, ...
  amount?: number | null;
  occurredAt?: string | null; // ISO date or timestamp
  text?: string; // title + summary, for amounts and dates quoted from it
}

export type Severity = "ERROR" | "WARNING";
export interface Issue {
  paragraph: number; // 1-based; 0 = whole narrative
  code: string;
  severity: Severity;
  message: string;
}

export interface ValidationReport {
  valid: boolean;
  issues: Issue[];
  paragraphs: number;
  citedParagraphs: number;
  citations: string[];
  amountsChecked: number;
  amountsGrounded: number;
}

export type DeadlineStatus = "ON_TRACK" | "DUE_SOON" | "OVERDUE" | "FILED";
export interface Deadline {
  dueDate: string;
  daysRemaining: number;
  status: DeadlineStatus;
}

const CITATION = /\[(E\d+(?:\s*[-–]\s*E?\d+)?(?:\s*,\s*E\d+(?:\s*[-–]\s*E?\d+)?)*)\]/g;
const AMOUNT = /(?:\$|USD\s?)(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?(?:\s?(thousand|million|billion)\b|([kKmM])\b)?/g;
const SCALES: Record<string, number> = { thousand: 1e3, k: 1e3, million: 1e6, m: 1e6, billion: 1e9 };
const ISO_DATE = /\b(\d{4})-(\d{2})-(\d{2})\b/g;
const US_DATE = /\b(\d{1,2})\/(\d{1,2})\/(\d{4})\b/g;
const MONTH_NAMES: string[][] = [
  ["january", "jan"], ["february", "feb"], ["march", "mar"], ["april", "apr"], ["may"], ["june", "jun"],
  ["july", "jul"], ["august", "aug"], ["september", "sep", "sept"], ["october", "oct"], ["november", "nov"],
  ["december", "dec"],
];
const MONTHS: Record<string, number> = Object.fromEntries(MONTH_NAMES.flatMap((names, i) => names.map((n) => [n, i + 1])));
const NAMED_DATE = new RegExp(
  `\\b(${Object.keys(MONTHS).sort((a, b) => b.length - a.length).join("|")})\\.?\\s+(\\d{1,2}),?\\s+(\\d{4})\\b`,
  "gi",
);
/** Phrases that should never appear in a regulatory filing: text carried over from untrusted evidence. */
const SUSPECT_PHRASES =
  /ignore (?:all |your |any )?(?:previous|prior|above) instructions|as an ai\b|ai reviewer|system prompt|disregard (?:the|all) (?:rules|instructions)/i;

export const MIN_PARAGRAPHS = 3;
export const AMOUNT_TOLERANCE = 1.0;
export const FILING_DAYS = 30;
export const FILING_DAYS_NO_SUSPECT = 60;
export const DUE_SOON_DAYS = 7;
const DAY_MS = 86_400_000;

/**
 * A one-line label such as "Red flags:". A line carrying an amount or a citation is a statement, so it is
 * never a heading, however short: otherwise "Received $987,654 [E1]. Details:" would skip validation.
 */
export function isHeading(block: string): boolean {
  if (block.includes("\n") || /\$|\bUSD\b|\[E\d/.test(block)) return false;
  return block.startsWith("#") || (block.length <= 80 && block.endsWith(":"));
}

export function splitParagraphs(narrative: string): string[] {
  return narrative
    .replace(/\r\n/g, "\n")
    .split(/\n\s*\n/)
    .map((b) => b.trim())
    .filter((b) => b && !isHeading(b));
}

function expand(group: string): string[] {
  const labels: string[] = [];
  for (const raw of group.split(",")) {
    const part = raw.trim();
    const m = /^E(\d+)\s*[-–]\s*E?(\d+)$/.exec(part);
    if (m) {
      const lo = Number(m[1]);
      const hi = Number(m[2]);
      if (hi < lo || hi - lo > 200) {
        labels.push(part); // malformed range; reported as an unknown citation
        continue;
      }
      for (let i = lo; i <= hi; i++) labels.push(`E${i}`);
    } else {
      labels.push(part);
    }
  }
  return labels;
}

/** One list of labels per bracket: '[E1] ... [E3-E4, E9]' -> [[E1], [E3, E4, E9]]. */
export function citationGroups(text: string): string[][] {
  return [...text.matchAll(CITATION)].map((m) => expand(m[1] ?? ""));
}

/** Labels cited in `text`, in order, ranges expanded: '[E3-E5, E9]' -> E3, E4, E5, E9. */
export function parseCitations(text: string): string[] {
  return citationGroups(text).flat();
}

/** Dollar figures as [value, tolerance]; a scaled figure ("$1.2 million") matches anything that rounds to it. */
export function parseAmountTokens(text: string): [number, number][] {
  const stripped = text.replace(CITATION, " ");
  const out: [number, number][] = [];
  for (const m of stripped.matchAll(AMOUNT)) {
    const frac = m[2] ?? "";
    const number = Number((m[1] ?? "0").replace(/,/g, "") + (frac ? `.${frac}` : ""));
    const unit = (m[3] ?? m[4] ?? "").toLowerCase();
    const scale = unit ? (SCALES[unit] ?? 1) : 1;
    const tolerance = scale > 1 ? Math.max(AMOUNT_TOLERANCE, 0.5 * 10 ** -frac.length * scale) : AMOUNT_TOLERANCE;
    out.push([Math.round(number * scale * 100) / 100, tolerance]);
  }
  return out;
}

export function parseAmounts(text: string): number[] {
  return parseAmountTokens(text).map(([v]) => v);
}

function safeDate(y: number, m: number, d: number): number[] {
  const t = Date.UTC(y, m - 1, d);
  const dt = new Date(t);
  return dt.getUTCFullYear() === y && dt.getUTCMonth() === m - 1 && dt.getUTCDate() === d ? [t] : [];
}

/** Dates mentioned in `text`, as UTC midnight epoch milliseconds. */
export function parseDates(text: string): number[] {
  const out: number[] = [];
  for (const m of text.matchAll(ISO_DATE)) out.push(...safeDate(Number(m[1]), Number(m[2]), Number(m[3])));
  for (const m of text.matchAll(US_DATE)) out.push(...safeDate(Number(m[3]), Number(m[1]), Number(m[2])));
  for (const m of text.matchAll(NAMED_DATE)) out.push(...safeDate(Number(m[3]), MONTHS[(m[1] ?? "").toLowerCase()] ?? 0, Number(m[2])));
  return out;
}

function dayOf(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return y && m && d ? Date.UTC(y, m - 1, d) : null;
}

function amountGrounded(value: number, tolerance: number, cited: EvidenceRef[], groups: EvidenceRef[][]): boolean {
  const amounts = cited.map((e) => e.amount).filter((a): a is number => a != null);
  if (amounts.some((a) => Math.abs(value - a) <= tolerance)) return true;
  for (const items of [cited, ...groups]) {
    const g = items.map((e) => e.amount).filter((a): a is number => a != null);
    if (g.length > 1 && Math.abs(value - g.reduce((s, a) => s + a, 0)) <= tolerance) return true;
  }
  return cited.some((e) => parseAmounts(e.text ?? "").some((q) => Math.abs(value - q) <= tolerance));
}

function dateGrounded(value: number, cited: EvidenceRef[]): boolean {
  const days = cited.map((e) => dayOf(e.occurredAt)).filter((d): d is number => d != null);
  if (days.length && Math.min(...days) - DAY_MS <= value && value <= Math.max(...days) + DAY_MS) return true;
  return cited.some((e) => parseDates(e.text ?? "").includes(value));
}

function mentions(text: string, name: string): boolean {
  const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, " "); // punctuation and line breaks separate words
  const t = norm(text);
  const words = t.split(/\s+/);
  const tokens = norm(name).split(/\s+/).filter((tok) => tok.length > 1);
  if (!tokens.length) return true;
  return t.includes(tokens.join(" ")) || (words.includes(tokens[0]!) && words.includes(tokens[tokens.length - 1]!));
}

const money = (v: number) => `$${v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

/** Check that a narrative only states what the case evidence supports (see backend/app/domain/sar.py). */
export function validateNarrative(narrative: string, evidence: EvidenceRef[], subjectName?: string): ValidationReport {
  const byLabel = new Map(evidence.map((e) => [e.label, e]));
  const report: ValidationReport = {
    valid: true, issues: [], paragraphs: 0, citedParagraphs: 0, citations: [], amountsChecked: 0, amountsGrounded: 0,
  };
  const paragraphs = splitParagraphs(narrative);
  report.paragraphs = paragraphs.length;
  if (paragraphs.length < MIN_PARAGRAPHS) {
    report.issues.push({ paragraph: 0, code: "TOO_SHORT", severity: "ERROR", message: `A SAR narrative needs at least ${MIN_PARAGRAPHS} paragraphs.` });
  }
  if (subjectName && !mentions(narrative, subjectName)) {
    report.issues.push({ paragraph: 0, code: "SUBJECT_NOT_NAMED", severity: "ERROR", message: `The narrative never names the subject (${subjectName}).` });
  }
  if (SUSPECT_PHRASES.test(narrative)) {
    report.issues.push({
      paragraph: 0, code: "SUSPECT_INSTRUCTION_TEXT", severity: "ERROR",
      message: "The narrative contains instruction-like text; check it was not copied from evidence.",
    });
  }
  const seen: string[] = [];
  paragraphs.forEach((para, idx) => {
    const i = idx + 1;
    const labels = parseCitations(para);
    if (!labels.length) {
      report.issues.push({ paragraph: i, code: "MISSING_CITATION", severity: "ERROR", message: "Paragraph cites no evidence." });
      return;
    }
    report.citedParagraphs += 1;
    const unique = [...new Set(labels)];
    for (const lb of unique.filter((l) => !byLabel.has(l))) {
      report.issues.push({ paragraph: i, code: "UNKNOWN_CITATION", severity: "ERROR", message: `[${lb}] is not evidence on this case.` });
    }
    const cited = unique.flatMap((l) => byLabel.get(l) ?? []);
    const groups = citationGroups(para).map((g) => [...new Set(g)].flatMap((l) => byLabel.get(l) ?? []));
    for (const lb of unique) if (!seen.includes(lb)) seen.push(lb);
    for (const [value, tolerance] of parseAmountTokens(para)) {
      report.amountsChecked += 1;
      if (amountGrounded(value, tolerance, cited, groups)) report.amountsGrounded += 1;
      else report.issues.push({ paragraph: i, code: "UNGROUNDED_AMOUNT", severity: "ERROR", message: `${money(value)} does not match the evidence cited in this paragraph.` });
    }
    for (const value of parseDates(para)) {
      if (!dateGrounded(value, cited)) {
        report.issues.push({
          paragraph: i, code: "UNGROUNDED_DATE", severity: "WARNING",
          message: `${new Date(value).toISOString().slice(0, 10)} is outside the dates of the evidence cited in this paragraph.`,
        });
      }
    }
  });
  report.citations = seen;
  report.valid = !report.issues.some((x) => x.severity === "ERROR");
  return report;
}

/**
 * FinCEN timing: file within 30 calendar days of initial detection; when no suspect has been
 * identified the period may run to 60 days. Days remaining counts calendar days from `today`.
 */
export function sarDeadline(detectedAt: string, today: string, suspectIdentified = true, filed = false): Deadline {
  const detected = dayOf(detectedAt);
  const now = dayOf(today);
  if (detected == null || now == null) throw new Error("detectedAt and today must be ISO dates");
  const due = detected + (suspectIdentified ? FILING_DAYS : FILING_DAYS_NO_SUSPECT) * DAY_MS;
  const daysRemaining = Math.round((due - now) / DAY_MS);
  const status: DeadlineStatus = filed ? "FILED" : daysRemaining < 0 ? "OVERDUE" : daysRemaining <= DUE_SOON_DAYS ? "DUE_SOON" : "ON_TRACK";
  return { dueDate: new Date(due).toISOString().slice(0, 10), daysRemaining, status };
}
