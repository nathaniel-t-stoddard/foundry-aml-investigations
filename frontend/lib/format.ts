export const pct = (x: number | null | undefined, dp = 0) =>
  x === null || x === undefined ? "–" : `${(x * 100).toFixed(dp)}%`;

export const num = (x: number | null | undefined, dp = 0) =>
  x === null || x === undefined
    ? "–"
    : x.toLocaleString("en-US", { minimumFractionDigits: dp, maximumFractionDigits: dp });

export function dateTime(iso: string | null | undefined): string {
  if (!iso) return "–";
  const d = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : `${iso}Z`);
  return d.toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZone: "UTC",
  });
}

export function date(iso: string | null | undefined): string {
  if (!iso) return "–";
  return new Date(iso.slice(0, 10)).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    timeZone: "UTC",
  });
}

export function hours(h: number | null | undefined): string {
  if (h === null || h === undefined) return "–";
  if (h < 48) return `${Math.round(h)} h`;
  return `${(h / 24).toFixed(1)} d`;
}

export function plural(n: number, one: string, many = `${one}s`) {
  return `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
}

export function money(x: number | null | undefined, dp = 0): string {
  if (x === null || x === undefined) return "–";
  return x.toLocaleString("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: dp,
    maximumFractionDigits: dp,
  });
}

/** $1.2M / $45k for tight spaces; exact amounts belong in tables. */
export function moneyShort(x: number | null | undefined): string {
  if (x === null || x === undefined) return "–";
  const a = Math.abs(x);
  if (a >= 1e6) return `$${(x / 1e6).toFixed(a >= 1e7 ? 0 : 1)}M`;
  if (a >= 1e3) return `$${(x / 1e3).toFixed(a >= 1e5 ? 0 : 1)}k`;
  return `$${x.toFixed(0)}`;
}

/** "structuring" / "FALSE_POSITIVE" to "Structuring" / "False positive". */
export function humanize(code: string | null | undefined): string {
  if (!code) return "–";
  const s = code.replace(/_/g, " ").toLowerCase();
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export function daysBetween(fromIso: string, toIso: string): number {
  return Math.round((Date.parse(toIso.slice(0, 10)) - Date.parse(fromIso.slice(0, 10))) / 86_400_000);
}
