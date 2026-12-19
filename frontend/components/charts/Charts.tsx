import { moneyShort, num } from "@/lib/format";

interface Pt {
  recall: number;
  precision: number;
}

/** Precision-recall curves for the model and rules-only ordering, with the 80% recall line. */
export function PrCurve({ model, rules, labels }: { model: Pt[]; rules: Pt[]; labels: [string, string] }) {
  const W = 560;
  const H = 300;
  const m = { l: 62, r: 14, t: 12, b: 38 };
  const x = (v: number) => m.l + v * (W - m.l - m.r);
  const y = (v: number) => H - m.b - v * (H - m.t - m.b);
  const path = (pts: Pt[]) =>
    pts
      .slice()
      .sort((a, b) => a.recall - b.recall)
      .map((p, i) => `${i ? "L" : "M"}${x(p.recall).toFixed(1)},${y(p.precision).toFixed(1)}`)
      .join(" ");
  const ticks = [0, 0.25, 0.5, 0.75, 1];
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      className="h-auto w-full max-w-[680px]"
      role="img"
      aria-label={`Precision against recall: ${labels[0]} and ${labels[1]}`}
    >
      {ticks.map((t) => (
        <g key={t}>
          <line x1={x(0)} x2={x(1)} y1={y(t)} y2={y(t)} stroke="#e4e8ef" />
          <text x={m.l - 8} y={y(t) + 4} textAnchor="end" fontSize={11.5} fill="#576075">
            {t.toFixed(2)}
          </text>
          <text x={x(t)} y={H - m.b + 18} textAnchor="middle" fontSize={11.5} fill="#576075">
            {Math.round(t * 100)}%
          </text>
        </g>
      ))}
      <line x1={x(0.8)} x2={x(0.8)} y1={y(0)} y2={y(1)} stroke="#8a93a6" strokeDasharray="3 3" />
      <text x={x(0.8) - 6} y={y(0.05)} textAnchor="end" fontSize={11.5} fill="#576075">
        80% of SARs found
      </text>
      <path d={path(rules)} fill="none" stroke="#8a93a6" strokeWidth={2} strokeDasharray="5 3" />
      <path d={path(model)} fill="none" stroke="#141b2d" strokeWidth={2.25} />
      <text x={x(0.5)} y={H - 4} textAnchor="middle" fontSize={12} fill="#313b52">
        Recall (share of SARs found)
      </text>
      <text transform={`translate(14 ${y(0.5)}) rotate(-90)`} textAnchor="middle" fontSize={12} fill="#313b52">
        Precision
      </text>
    </svg>
  );
}

/** Horizontal bars for a ranked list (feature importance and the like). */
export function RankBars({
  rows,
  format = (v) => v.toFixed(3),
}: {
  rows: { label: string; value: number }[];
  format?: (v: number) => string;
}) {
  const max = Math.max(1e-9, ...rows.map((r) => Math.abs(r.value)));
  return (
    <ul className="space-y-1.5 text-[13.5px]">
      {rows.map((r) => (
        <li key={r.label} className="grid grid-cols-[minmax(0,11rem)_minmax(3rem,1fr)_3.5rem] items-center gap-3">
          <span className="truncate" title={r.label}>
            {r.label}
          </span>
          <span className="h-2 rounded-full bg-rule-soft">
            <span
              className="block h-full rounded-full bg-ink-2"
              style={{ width: `${(Math.abs(r.value) / max) * 100}%` }}
            />
          </span>
          <span className="num text-right text-muted">{format(r.value)}</span>
        </li>
      ))}
    </ul>
  );
}

/**
 * Splink match weights as a diverging bar chart: each comparison adds or subtracts evidence (in bits)
 * from the prior. Bars right of zero say "same person", left say "different".
 */
export function WeightBars({ rows }: { rows: { label: string; value: number | null; detail?: string }[] }) {
  const shown = rows.filter((r) => r.value !== null) as { label: string; value: number; detail?: string }[];
  const max = Math.max(1, ...shown.map((r) => Math.abs(r.value)));
  return (
    <table className="w-full text-[13.5px]">
      <caption className="sr-only">Match weight contributed by each comparison</caption>
      <tbody>
        {shown.map((r) => (
          <tr key={r.label}>
            <th scope="row" className="w-36 py-1 pr-3 text-left font-normal">
              {r.label}
              {r.detail ? <div className="text-[12px] text-muted">{r.detail}</div> : null}
            </th>
            <td className="py-1">
              <div className="relative h-3">
                <div className="absolute inset-y-[-3px] left-1/2 w-px bg-rule" />
                <div
                  className={
                    r.value >= 0
                      ? "absolute inset-y-0 left-1/2 rounded-r-sm bg-clear"
                      : "absolute inset-y-0 right-1/2 rounded-l-sm bg-risk"
                  }
                  style={{ width: `${(Math.abs(r.value) / max) * 50}%` }}
                />
              </div>
            </td>
            <td className="num w-16 py-1 pl-3 text-right">
              {r.value > 0 ? "+" : ""}
              {r.value.toFixed(1)}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Money in and out per monitoring period, as paired columns with a table equivalent in the title. */
export function FlowColumns({ rows }: { rows: { period: number; in: number; out: number; count: number }[] }) {
  const W = 420;
  const H = 150;
  const max = Math.max(1, ...rows.flatMap((r) => [r.in, r.out]));
  const slot = (W - 20) / Math.max(1, rows.length);
  const bw = Math.min(18, slot / 3);
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      className="h-auto w-full"
      role="img"
      aria-label={rows.map((r) => `Period ${r.period}: in ${moneyShort(r.in)}, out ${moneyShort(r.out)}`).join("; ")}
    >
      {rows.map((r, i) => {
        const x0 = 10 + i * slot + slot / 2;
        const hi = ((H - 34) * r.in) / max;
        const ho = ((H - 34) * r.out) / max;
        return (
          <g key={r.period}>
            <rect x={x0 - bw - 1} y={H - 20 - hi} width={bw} height={hi} fill="#313b52">
              <title>
                Period {r.period}: received {moneyShort(r.in)} in {num(r.count)} transactions
              </title>
            </rect>
            <rect x={x0 + 1} y={H - 20 - ho} width={bw} height={ho} fill="#aab2c2">
              <title>
                Period {r.period}: sent {moneyShort(r.out)}
              </title>
            </rect>
            <text x={x0} y={H - 5} textAnchor="middle" fontSize={11.5} fill="#576075">
              P{r.period}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
