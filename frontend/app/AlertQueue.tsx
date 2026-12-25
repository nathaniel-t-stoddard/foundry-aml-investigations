"use client";

import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useMemo } from "react";
import { useUi } from "@/components/shell/ui-context";
import { Button } from "@/components/ui/Button";
import { PageHeader } from "@/components/ui/PageHeader";
import { ScoreBar } from "@/components/ui/ScoreBar";
import { Section } from "@/components/ui/Section";
import { Empty, ErrorState, ListLoading, Loading, Pending } from "@/components/ui/States";
import { Tag } from "@/components/ui/Tag";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { date, dateTime, money, moneyShort, num } from "@/lib/format";
import { useSearch } from "@/lib/ontology/hooks";
import type { Alert } from "@/lib/ontology/types";

interface ModelSummary {
  summary: Record<string, number>;
}

const PRIORITIES = ["ALL", "HIGH", "MEDIUM", "LOW"] as const;

/** Rules-only ordering, as the backtest defines it: total rule severity, then money received. */
export function rulesOrder(alerts: Alert[]): Map<string, number> {
  const maxIn = Math.max(1, ...alerts.map((a) => a.totalIn ?? 0));
  const ranked = [...alerts].sort(
    (a, b) =>
      (b.ruleScore ?? 0) + (b.totalIn ?? 0) / (maxIn + 1) - ((a.ruleScore ?? 0) + (a.totalIn ?? 0) / (maxIn + 1)),
  );
  return new Map(ranked.map((a, i) => [a.alertId, i + 1]));
}

function AlertDetail({ alert, rank }: { alert: Alert; rank: { model?: number; rules?: number; of: number } }) {
  const { openAction } = useUi();
  const { can } = useAuth();
  const txnIds = (alert.triggerTxnIds ?? "").split(",").filter(Boolean).slice(0, 25);
  const txns = useSearch(
    "Transaction",
    { where: { txnId: { $in: txnIds } }, orderBy: { postedAt: "asc" }, pageSize: 25 },
    txnIds.length > 0,
  );
  const reasons = (alert.reasons ?? "").split(" | ").filter(Boolean);
  const rules = (alert.ruleDetails ?? "").split("\n").filter(Boolean);
  const open = alert.status === "NEW" || alert.status === "IN_REVIEW";
  const mayAct = can("analyst") || can("senior_investigator");
  return (
    <div className="space-y-5 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link href={`/entities/${alert.entityId}`} className="doc-title text-[23px] hover:underline">
            {alert.entityName}
          </Link>
          <p className="mt-1 text-[13.5px] text-muted">
            {alert.alertId}, {alert.entityType === "BUSINESS" ? "business" : "individual"} customer, activity from{" "}
            {date(alert.periodStart)} to {date(alert.periodEnd)}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Tag
            value={alert.priority}
            label={`${alert.priority === "HIGH" ? "High" : alert.priority === "MEDIUM" ? "Medium" : "Low"} priority`}
          />
          <Tag value={alert.status} />
        </div>
      </div>

      <dl className="grid grid-cols-2 gap-x-6 gap-y-3 border-y border-rule-soft py-3 text-[13.5px] sm:grid-cols-4">
        <div>
          <dt className="text-muted">Model score</dt>
          <dd className="mt-0.5">
            <ScoreBar value={alert.modelScore} />
          </dd>
        </div>
        <div>
          <dt className="text-muted">Queue position</dt>
          <dd className="num mt-0.5 text-[15px] font-semibold">
            {rank.model ? `#${rank.model} of ${rank.of}` : "–"}
            {rank.rules ? (
              <span className="block text-[13px] font-normal text-muted">rules alone: #{rank.rules}</span>
            ) : null}
          </dd>
        </div>
        <div>
          <dt className="text-muted">Received</dt>
          <dd className="num mt-0.5 text-[15px]">{money(alert.totalIn)}</dd>
        </div>
        <div>
          <dt className="text-muted">Sent</dt>
          <dd className="num mt-0.5 text-[15px]">{money(alert.totalOut)}</dd>
        </div>
      </dl>

      <div className="grid gap-5 md:grid-cols-2">
        <div>
          <h3 className="mb-1.5 text-[13.5px] font-semibold">What the model weighed</h3>
          <ul className="list-disc space-y-1 pl-5 text-[14px]">
            {reasons.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </div>
        <div>
          <h3 className="mb-1.5 text-[13.5px] font-semibold">Rules that fired</h3>
          <ul className="space-y-1.5 text-[14px]">
            {rules.map((r) => {
              const [code, ...rest] = r.split(" ");
              return (
                <li key={r} className="flex gap-2">
                  <span className="num shrink-0 text-muted">{code}</span>
                  <span>{rest.join(" ")}</span>
                </li>
              );
            })}
          </ul>
        </div>
      </div>

      <div>
        <h3 className="mb-1.5 text-[13.5px] font-semibold">
          Transactions behind the alert
          <span className="ml-1.5 font-normal text-muted">
            {num(alert.triggerTxnCount)} in total
            {txnIds.length < (alert.triggerTxnCount ?? 0) ? `, first ${txnIds.length} shown` : ""}
          </span>
        </h3>
        {txns.isLoading ? <Loading /> : null}
        {txns.error ? <ErrorState error={txns.error} /> : null}
        {txns.data ? (
          <div className="overflow-x-auto rounded-[4px] border border-rule-soft">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Posted</th>
                  <th>Channel</th>
                  <th className="num">Amount</th>
                  <th>Counterparty</th>
                  <th>Memo</th>
                </tr>
              </thead>
              <tbody>
                {txns.data.data.map((t) => (
                  <tr key={t.txnId}>
                    <td className="whitespace-nowrap">{dateTime(t.postedAt)}</td>
                    <td className="whitespace-nowrap">
                      {t.channel} {t.direction === "CR" ? "in" : "out"}
                      {t.highRiskJurisdiction ? (
                        <Tag value="HIGH" label={t.counterpartyCountry ?? "High risk"} className="ml-1.5" />
                      ) : null}
                    </td>
                    <td className="num whitespace-nowrap">{money(t.amount, 2)}</td>
                    <td>{t.counterpartyName ?? "–"}</td>
                    <td className="max-w-[18rem] text-[13px] break-words text-muted">{t.memo ?? ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </div>

      {open ? (
        <div className="flex flex-wrap items-center gap-2 border-t border-rule-soft pt-4">
          <Button
            variant="primary"
            onClick={() =>
              openAction({ action: "escalateAlert", prefill: { alert: alert.alertId }, locked: ["alert"] })
            }
          >
            Escalate to a case
          </Button>
          <Button
            onClick={() => openAction({ action: "dismissAlert", prefill: { alert: alert.alertId }, locked: ["alert"] })}
          >
            Close without a case
          </Button>
          {!mayAct ? (
            <span className="text-[13px] text-muted">Your role can review alerts but not disposition them.</span>
          ) : null}
        </div>
      ) : alert.caseId ? (
        <p className="border-t border-rule-soft pt-4 text-[14px]">
          Escalated to{" "}
          <Link href={`/cases/${alert.caseId}`} className="font-medium underline">
            {alert.caseId}
          </Link>
          .
        </p>
      ) : (
        <p className="border-t border-rule-soft pt-4 text-[14px] text-muted">
          Closed {alert.closedBy ? `by ${alert.closedBy}` : ""}:{" "}
          {alert.dispositionNote ?? alert.disposition ?? "no note"}.
        </p>
      )}
    </div>
  );
}

export function AlertQueue() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const { ready } = useAuth();
  const priority = (params.get("priority") ?? "ALL") as (typeof PRIORITIES)[number];
  const where = { period: 5, status: { $in: ["NEW", "IN_REVIEW"] }, ...(priority === "ALL" ? {} : { priority }) };
  const queue = useSearch("Alert", { where, orderBy: { modelScore: "desc" }, pageSize: 200 });
  const all = useSearch("Alert", { where: { period: 5, status: { $in: ["NEW", "IN_REVIEW"] } }, pageSize: 200 });
  const model = useQuery<ModelSummary>({
    queryKey: ["model-report"],
    queryFn: () => api("/api/pipeline/model-report"),
    enabled: ready,
  });
  const ranks = useMemo(() => rulesOrder(all.data?.data ?? []), [all.data]);
  const modelRanks = useMemo(
    () =>
      new Map(
        [...(all.data?.data ?? [])]
          .sort((a, b) => (b.modelScore ?? 0) - (a.modelScore ?? 0))
          .map((a, i) => [a.alertId, i + 1]),
      ),
    [all.data],
  );
  const rows = queue.data?.data ?? [];
  const selectedId = params.get("alert") ?? rows[0]?.alertId;
  const selected = useSearch("Alert", { where: { alertId: selectedId ?? "" }, pageSize: 1 }, Boolean(selectedId));
  const alert = selected.data?.data[0];

  const set = (key: string, value: string | null) => {
    const next = new URLSearchParams(params.toString());
    if (value === null) next.delete(key);
    else next.set(key, value);
    router.replace(`${pathname}?${next.toString()}`, { scroll: false });
  };
  const s = model.data?.summary;
  const high = (all.data?.data ?? []).filter((a) => a.priority === "HIGH").length;

  return (
    <>
      <PageHeader title="Alert queue">
        {/* Rendered while loading too, with placeholders, so the grid below does not shift when data arrives. */}
        {all.error ? null : (
          <p aria-busy={!all.data || model.isPending}>
            {all.data ? num(all.data.totalCount) : <Pending ch={3} />} open alerts from the monitoring period ending{" "}
            {all.data ? date(all.data.data[0]?.periodEnd) : <Pending ch={11} />}, {all.data ? high : <Pending ch={2} />}{" "}
            of them high priority, ranked by the alert model.
            {s || model.isPending ? (
              <>
                {" "}
                In the backtest the model found 80% of SARs within {s ? num(s.reviews_at_80_model) : <Pending ch={3} />}{" "}
                reviews; ordering by rules alone took {s ? num(s.reviews_at_80_rules) : <Pending ch={3} />}.
              </>
            ) : null}
          </p>
        )}
      </PageHeader>

      <div className="grid gap-5 lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
        <Section
          title="Ranked alerts"
          flush
          aside={
            <fieldset className="flex gap-1" aria-label="Filter by priority">
              {PRIORITIES.map((p) => (
                <button
                  key={p}
                  type="button"
                  aria-pressed={priority === p}
                  onClick={() => set("priority", p === "ALL" ? null : p)}
                  className={clsx(
                    "rounded-[4px] px-2 py-0.5 text-[13px]",
                    priority === p ? "bg-ink text-white" : "text-ink-2 hover:bg-rule-soft",
                  )}
                >
                  {p === "ALL" ? "All" : p.charAt(0) + p.slice(1).toLowerCase()}
                </button>
              ))}
            </fieldset>
          }
        >
          {queue.isPending ? <ListLoading label="Loading the queue" /> : null}
          {queue.error ? (
            <div className="p-4">
              <ErrorState error={queue.error} />
            </div>
          ) : null}
          {queue.data && rows.length === 0 ? <Empty>No open alerts at this priority.</Empty> : null}
          {rows.length ? (
            <div className="max-h-[calc(100dvh-15rem)] overflow-y-auto">
              <table className="data-table" aria-label="Open alerts">
                <thead className="sticky top-0 bg-sheet">
                  <tr>
                    <th className="num">#</th>
                    <th>Customer</th>
                    <th className="num">Received</th>
                    <th>Score</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((a) => (
                    <tr
                      key={a.alertId}
                      className="queue-row"
                      aria-selected={a.alertId === selectedId}
                      onClick={() => set("alert", a.alertId)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          set("alert", a.alertId);
                        }
                      }}
                      tabIndex={0}
                    >
                      <td className="num text-muted">{modelRanks.get(a.alertId) ?? ""}</td>
                      <td>
                        <div className="font-medium">{a.entityName}</div>
                        <div className="text-[12.5px] text-muted">{a.ruleNames}</div>
                      </td>
                      <td className="num whitespace-nowrap">{moneyShort(a.totalIn)}</td>
                      <td className="whitespace-nowrap">
                        <ScoreBar value={a.modelScore} />
                        {a.priority === "HIGH" ? (
                          <div className="mt-1 text-[12px] font-medium text-risk">High priority</div>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </Section>

        <section className="sheet min-w-0" aria-label="Selected alert">
          {alert ? (
            <AlertDetail
              alert={alert}
              rank={{
                model: modelRanks.get(alert.alertId),
                rules: ranks.get(alert.alertId),
                of: all.data?.totalCount ?? 0,
              }}
            />
          ) : selected.isLoading ? (
            <Loading />
          ) : (
            <Empty>Select an alert.</Empty>
          )}
        </section>
      </div>
    </>
  );
}
