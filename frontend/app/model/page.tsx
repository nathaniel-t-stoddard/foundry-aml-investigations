"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { PrCurve, RankBars } from "@/components/charts/Charts";
import { Button } from "@/components/ui/Button";
import { PageHeader } from "@/components/ui/PageHeader";
import { Section } from "@/components/ui/Section";
import { ErrorState, Loading } from "@/components/ui/States";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { humanize, num, pct } from "@/lib/format";

interface ModelReport {
  summary: Record<string, number>;
  importance: { feature: string; value: number }[];
  prCurveModel: { recall: number; precision: number }[];
  prCurveRules: { recall: number; precision: number }[];
}
interface ErRow {
  party_type: string;
  comparison: string;
  level: string;
  m_probability: number;
  u_probability: number;
  match_weight: number;
}
interface Benchmarks {
  er?: { method: string; precision: number; recall: number; f1: number; predictedPairs: number }[];
  generatedAt?: string;
}

const FEATURE: Record<string, string> = {
  total_in: "Money received",
  total_out: "Money sent",
  max_credit: "Largest single credit",
  txn_count: "Transactions in the period",
  cash_in: "Cash received",
  cash_deposits: "Cash deposits",
  cash_near_ctr_count: "Cash deposits just under $10,000",
  cash_near_ctr_total: "Total of those deposits",
  cash_over_ctr_count: "Cash deposits over $10,000",
  cash_branches: "Branches used for cash",
  cash_out_of_area_count: "Cash deposits outside the home state",
  inbound_sources: "Distinct payers",
  outbound_targets: "Distinct payees",
  wire_in: "Wires received",
  wire_out: "Wires sent",
  wire_out_share: "Share of outflow by wire",
  high_risk_wire_in: "Wires from high-risk jurisdictions",
  high_risk_wire_out: "Wires to high-risk jurisdictions",
  high_risk_countries: "High-risk countries involved",
  rapid_out_ratio: "Share moved out within 3 days",
  foreign_return_amount: "Money returning from abroad",
  shared_device_entities: "Customers sharing a device",
  shared_address_entities: "Customers sharing an address",
  shared_phone_entities: "Customers sharing a phone",
  relationship_days: "Length of relationship",
  newest_account_days: "Age of newest account",
  kyc_rank: "KYC risk rating",
  is_business: "Business customer",
  cash_intensive: "Cash-intensive business",
  receives_payroll: "Receives payroll",
  card_purchases: "Card purchases",
  round_credits: "Round-dollar credits",
  watchlist_score: "Closest watchlist match",
  watchlist_payment_count: "Payments to watchlist names",
  rule_count: "Rules that fired",
  rule_score: "Rule severity",
};

const FIELD: Record<string, string> = {
  first_name_canonical: "First name, nicknames resolved",
  last_name: "Last name",
  dob: "Date of birth",
  location: "Address",
  phone: "Phone",
  email: "Email",
  business_name: "Business name",
  tax_id: "Tax ID (EIN)",
};

/** Splink's level descriptions, in words an investigator would use. */
export function levelLabel(level: string): string {
  if (/^Exact match/.test(level)) return "Exact match";
  if (level === "All other comparisons") return "Anything else";
  const jw = level.match(/^Jaro-Winkler distance of .+ >= ([\d.]+)$/);
  if (jw) return `Spelling similarity at least ${jw[1]}`;
  if (/^Levenshtein distance <= 1$/.test(level)) return "One digit different";
  const days = level.match(/^Abs date difference <= (\d+) (month|year)$/);
  if (days) return `Within ${days[1]} ${days[2]}${days[1] === "1" ? "" : "s"}`;
  if (level === "Same address and zip") return "Same street address";
  if (level === "Same zip") return "Same ZIP code only";
  return level;
}

function useApi<T>(key: string, path: string) {
  const { ready } = useAuth();
  return useQuery<T>({ queryKey: [key], queryFn: () => api<T>(path), enabled: ready, retry: false });
}

export default function ModelPage() {
  const report = useApi<ModelReport>("model-report", "/api/pipeline/model-report");
  const er = useApi<{ data: ErRow[] }>("er-model", "/api/pipeline/er-model");
  const bench = useApi<Benchmarks>("benchmarks", "/api/pipeline/benchmarks");
  const s = report.data?.summary;
  const measurable = (report.data?.importance ?? []).filter((r) => r.value >= 0.0005);
  const [party, setParty] = useState<"PERSON" | "BUSINESS">("PERSON");
  const rows = (er.data?.data ?? []).filter((r) => r.party_type === party);
  const prior = rows.find((r) => r.comparison === "prior");
  const comparisons = [...new Set(rows.map((r) => r.comparison))].filter((c) => c !== "prior");
  const priorOdds = prior ? Math.round(1 + 2 ** -prior.match_weight) : null;
  return (
    <>
      <PageHeader title="Models">
        <p>
          Two models sit in the pipeline: a gradient-boosted scorer that orders the alert queue, and a Fellegi-Sunter
          model (Splink) that decides which records describe the same customer. Every figure on this page is computed by
          the pipeline build on synthetic data.
        </p>
      </PageHeader>

      {report.isLoading ? <Loading /> : null}
      {report.error ? <ErrorState error={report.error} /> : null}
      {s && report.data ? (
        <div className="grid gap-5 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          <Section title="Alert prioritisation, backtested" aside={`${num(s.alerts)} alerts, ${num(s.positives)} SARs`}>
            <p className="mb-3 max-w-[70ch] text-[14.5px]">
              Each period is scored by a model trained only on earlier periods. To find 80% of the SARs an investigator
              works <strong>{num(s.reviews_at_80_model)}</strong> alerts in model order, against{" "}
              <strong>{num(s.reviews_at_80_rules)}</strong> in rules-only order: {pct(s.fp_reduction_at_80)} fewer false
              positives worked. At 90% recall it is {num(s.reviews_at_90_model)} against {num(s.reviews_at_90_rules)}.
            </p>
            <PrCurve
              model={report.data.prCurveModel}
              rules={report.data.prCurveRules}
              labels={["model", "rules only"]}
            />
            <p className="mt-1 text-[13px] text-muted">
              Solid line: the model (PR-AUC {(s.pr_auc_model ?? 0).toFixed(3)}). Dashed: rules only (PR-AUC{" "}
              {(s.pr_auc_rules ?? 0).toFixed(3)}). Labels come from the legacy system's dispositions, which include
              missed SARs and defensive filings.
            </p>
          </Section>
          <Section title="What the scorer relies on" aside="permutation importance, backtest">
            <RankBars
              rows={measurable.map((r) => ({ label: FEATURE[r.feature] ?? humanize(r.feature), value: r.value }))}
            />
            <p className="mt-3 text-[13px] text-muted">
              Drop in backtest PR-AUC when one feature is shuffled. The other{" "}
              {report.data.importance.length - measurable.length} features changed it by less than 0.0005 on their own;
              most overlap with the ones above, so shuffling a single one leaves the model enough to go on.
            </p>
          </Section>
        </div>
      ) : null}

      <div className="mt-5 grid gap-5 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <Section title="Entity resolution accuracy" aside="pairwise, against the generator's ground truth">
          {bench.data?.er ? (
            <table className="data-table">
              <thead>
                <tr>
                  <th>Method</th>
                  <th className="num">Precision</th>
                  <th className="num">Recall</th>
                  <th className="num">F1</th>
                </tr>
              </thead>
              <tbody>
                {bench.data.er.map((r) => (
                  <tr key={r.method}>
                    <td>{r.method}</td>
                    <td className="num">{r.precision.toFixed(3)}</td>
                    <td className="num">{r.recall.toFixed(3)}</td>
                    <td className="num font-semibold">{r.f1.toFixed(3)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p className="text-[14px] text-muted">
              Run <code>make bench</code> to measure entity resolution against the ground truth; the results appear here
              and in docs/benchmarks.md.
            </p>
          )}
        </Section>
        <Section
          title="How the record matcher weighs evidence"
          aside={
            <fieldset className="flex gap-1" aria-label="Party type">
              {(["PERSON", "BUSINESS"] as const).map((p) => (
                <Button
                  key={p}
                  size="sm"
                  variant={party === p ? "primary" : "ghost"}
                  onClick={() => setParty(p)}
                  aria-pressed={party === p}
                >
                  {p === "PERSON" ? "Individuals" : "Businesses"}
                </Button>
              ))}
            </fieldset>
          }
        >
          {er.error ? (
            <ErrorState error={er.error} />
          ) : !er.data ? (
            <Loading />
          ) : (
            <>
              <p className="mb-3 max-w-[70ch] text-[14px]">
                Each field adds or subtracts evidence, in bits, depending on how well two records agree.
                {priorOdds
                  ? ` Before looking at any field, two records are the same customer about 1 time in ${num(priorOdds)}.`
                  : ""}{" "}
                Weights were learned by expectation maximisation, without labels.
              </p>
              <div className="max-h-[440px] overflow-y-auto">
                <table className="data-table">
                  <thead className="sticky top-0 bg-sheet">
                    <tr>
                      <th>When the field is</th>
                      <th className="num">Among true matches</th>
                      <th className="num">Among non-matches</th>
                      <th className="num">Weight</th>
                    </tr>
                  </thead>
                  {comparisons.map((c) => (
                    <tbody key={c}>
                      <tr>
                        <th
                          colSpan={4}
                          scope="colgroup"
                          className="bg-paper text-left text-[13px] font-semibold text-ink"
                        >
                          {FIELD[c] ?? humanize(c)}
                        </th>
                      </tr>
                      {rows
                        .filter((r) => r.comparison === c)
                        .map((r) => (
                          <tr key={r.level}>
                            <td className="pl-5 text-[13.5px]">{levelLabel(r.level)}</td>
                            <td className="num text-[13.5px]">{pct(r.m_probability, 1)}</td>
                            <td className="num text-[13.5px]">{pct(r.u_probability, 1)}</td>
                            <td
                              className={
                                r.match_weight >= 0 ? "num text-[13.5px] text-clear" : "num text-[13.5px] text-risk"
                              }
                            >
                              {r.match_weight > 0 ? "+" : r.match_weight < 0 ? "−" : ""}
                              {Math.abs(r.match_weight).toFixed(1)}
                            </td>
                          </tr>
                        ))}
                    </tbody>
                  ))}
                </table>
              </div>
            </>
          )}
        </Section>
      </div>
    </>
  );
}
