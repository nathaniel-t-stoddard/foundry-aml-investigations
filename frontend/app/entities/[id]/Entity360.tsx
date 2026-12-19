"use client";

import clsx from "clsx";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { FlowColumns } from "@/components/charts/Charts";
import { type NetEdge, type NetNode, NetworkGraph } from "@/components/charts/NetworkGraph";
import { PageHeader } from "@/components/ui/PageHeader";
import { ScoreBar } from "@/components/ui/ScoreBar";
import { Section } from "@/components/ui/Section";
import { Empty, ErrorState, Loading } from "@/components/ui/States";
import { Tag } from "@/components/ui/Tag";
import { date, dateTime, money, moneyShort, num } from "@/lib/format";
import { SOURCE_SYSTEM, TYPOLOGY } from "@/lib/labels";
import { useFunction, useObject, useSearch } from "@/lib/ontology/hooks";
import type { Entity } from "@/lib/ontology/types";

interface RiskSummary {
  alerts: {
    alertId: string;
    period: number;
    status: string;
    priority: string;
    modelScore: number;
    ruleNames: string;
    caseId: string | null;
  }[];
  cases: {
    caseId: string;
    title: string;
    status: string;
    typology: string;
    openedAt: string;
    sarReference: string | null;
    origin: string;
  }[];
  screeningHits: {
    hitId: string;
    listedName: string;
    screeningScore: number;
    status: string;
    recommendation: string;
  }[];
  activityByPeriod: { period: number; in: number; out: number; count: number }[];
  activityByChannel: { channel: string; direction: string; count: number; amount: number }[];
}

/** A resolved field and the source record it was taken from: survivorship made visible. */
function Field({ label, value, source }: { label: string; value: React.ReactNode; source?: string | null }) {
  return (
    <div className="grid grid-cols-[8.5rem_1fr] gap-3 border-b border-rule-soft py-2 text-[14px] last:border-0">
      <dt className="text-muted">{label}</dt>
      <dd>
        {value ?? "–"}
        {source ? <div className="text-[12px] text-muted">from record {source}</div> : null}
      </dd>
    </div>
  );
}

function Network({ entityId }: { entityId: string }) {
  const [hops, setHops] = useState(1);
  const net = useFunction<{ nodes: NetNode[]; edges: NetEdge[]; truncated?: boolean }>("entityNetwork", {
    entityId,
    hops,
  });
  const flows = [...(net.data?.edges ?? [])].sort((a, b) => b.amount - a.amount);
  const name = (id: string) => net.data?.nodes.find((n) => n.id === id)?.label ?? id;
  return (
    <Section
      title="Money flows"
      aside={
        <fieldset className="flex gap-1" aria-label="Network depth">
          {[1, 2].map((h) => (
            <button
              key={h}
              type="button"
              aria-pressed={hops === h}
              onClick={() => setHops(h)}
              className={clsx(
                "rounded-[4px] px-2 py-0.5 text-[13px]",
                hops === h ? "bg-ink text-white" : "text-ink-2 hover:bg-rule-soft",
              )}
            >
              {h === 1 ? "Direct" : "Two steps"}
            </button>
          ))}
        </fieldset>
      }
    >
      {net.isLoading ? <Loading label="Building the network" /> : null}
      {net.error ? <ErrorState error={net.error} /> : null}
      {net.data ? (
        <div className="grid gap-4 2xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          <div>
            <NetworkGraph nodes={net.data.nodes} edges={net.data.edges} />
            <p className="mt-1 text-[12.5px] text-muted">
              Circles are customers, squares are outside counterparties. Red outlines mark alerts, prior SARs or
              watchlist hits; amber marks high-risk jurisdictions. Arrows point the way money moved; select a customer
              to open their page.
            </p>
          </div>
          <div className="max-h-[480px] overflow-y-auto">
            <table className="data-table">
              <caption className="sr-only">Money flows, largest first</caption>
              <thead className="sticky top-0 bg-sheet">
                <tr>
                  <th>From</th>
                  <th>To</th>
                  <th className="num">Amount</th>
                </tr>
              </thead>
              <tbody>
                {flows.slice(0, 40).map((e) => (
                  <tr key={e.flowId}>
                    <td className="text-[13.5px]">{name(e.sourceId)}</td>
                    <td className="text-[13.5px]">{name(e.targetId)}</td>
                    <td className="num text-[13.5px] whitespace-nowrap">
                      {moneyShort(e.amount)}
                      <div className="text-[12px] text-muted">{e.txnCount} txns</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </Section>
  );
}

function Profile({ e }: { e: Entity }) {
  return (
    <Section title="Resolved profile" aside={`${num(e.recordCount)} source records`}>
      <dl>
        <Field label="Name" value={e.displayName} source={e.nameSource} />
        {e.entityType === "PERSON" ? <Field label="Date of birth" value={date(e.dob)} source={e.dobSource} /> : null}
        {e.entityType === "BUSINESS" ? <Field label="Industry" value={e.industry ?? e.naics} /> : null}
        <Field label="Tax ID" value={e.taxIdMasked} />
        <Field
          label="Address"
          value={[e.addressLine, e.unit, e.city, e.state, e.zip5].filter(Boolean).join(", ")}
          source={e.addressSource}
        />
        <Field label="Phone" value={e.phone} source={e.phoneSource} />
        <Field label="Email" value={e.email} source={e.emailSource} />
        {e.beneficialOwners ? <Field label="Beneficial owners" value={e.beneficialOwners} /> : null}
        <Field
          label="Shared with others"
          value={
            [
              e.sharedDeviceEntities ? `device with ${e.sharedDeviceEntities}` : null,
              e.sharedPhoneEntities ? `phone with ${e.sharedPhoneEntities}` : null,
              e.sharedAddressEntities ? `address with ${e.sharedAddressEntities}` : null,
            ]
              .filter(Boolean)
              .join("; ") || "Nothing shared"
          }
        />
      </dl>
    </Section>
  );
}

export function Entity360() {
  const { id } = useParams<{ id: string }>();
  const entity = useObject("Entity", id);
  const risk = useFunction<RiskSummary>("entityRiskSummary", { entityId: id }, Boolean(id));
  const records = useSearch("SourceRecord", {
    where: { entityId: id },
    orderBy: { sourceSystem: "asc" },
    pageSize: 50,
  });
  const txns = useSearch("Transaction", { where: { entityId: id }, orderBy: { postedAt: "desc" }, pageSize: 60 });
  if (entity.error) return <ErrorState error={entity.error} />;
  const e = entity.data;
  if (!e) return <Loading label="Loading the customer" />;
  const systems = (e.sourceSystems ?? "").split(",").filter(Boolean);
  return (
    <>
      <PageHeader
        title={e.displayName}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Tag value={e.kycRisk} label={`KYC risk ${(e.kycRisk ?? "").toLowerCase()}`} />
            {e.currentPriority ? (
              <Tag value={e.currentPriority} label={`Alert priority ${e.currentPriority.toLowerCase()}`} />
            ) : null}
            {(e.openWatchlistHits ?? 0) > 0 ? (
              <Tag
                tone="risk"
                label={`${e.openWatchlistHits} open watchlist hit${e.openWatchlistHits === 1 ? "" : "s"}`}
              />
            ) : null}
          </div>
        }
      >
        <p>
          {e.entityType === "BUSINESS" ? "Business" : "Individual"} customer since {date(e.customerSince)}, resolved
          from {num(e.recordCount)} records in {systems.map((s) => SOURCE_SYSTEM[s] ?? s).join(", ")}.{" "}
          {num(e.accountCount)} accounts; {money(e.totalIn)} received and {money(e.totalOut)} sent across{" "}
          {num(e.txnCount)} transactions.
          {(e.priorSarCount ?? 0) > 0 ? ` ${e.priorSarCount} SAR${e.priorSarCount === 1 ? "" : "s"} filed before.` : ""}
        </p>
      </PageHeader>

      <div className="grid gap-5 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Network entityId={id} />
        <div className="space-y-5">
          <Profile e={e} />
          <Section title="Activity by monitoring period" aside="dark: received, light: sent">
            {risk.data ? <FlowColumns rows={risk.data.activityByPeriod} /> : <Loading />}
          </Section>
        </div>
      </div>

      <div className="mt-5 grid gap-5 xl:grid-cols-2">
        <Section title="Alerts and cases" flush>
          {risk.data ? (
            <table className="data-table">
              <tbody>
                {risk.data.cases.map((c) => (
                  <tr key={c.caseId}>
                    <td>
                      <Link href={`/cases/${c.caseId}`} className="font-medium hover:underline">
                        {c.caseId}
                      </Link>
                      <div className="text-[12.5px] text-muted">
                        {TYPOLOGY[c.typology] ?? c.typology}, opened {date(c.openedAt)}
                        {c.sarReference ? `, filed as ${c.sarReference}` : ""}
                      </div>
                    </td>
                    <td className="text-right">
                      <Tag value={c.status} />
                    </td>
                  </tr>
                ))}
                {risk.data.alerts.map((a) => (
                  <tr key={a.alertId}>
                    <td>
                      <Link href={`/?alert=${a.alertId}`} className="font-medium hover:underline">
                        {a.alertId}
                      </Link>
                      <div className="text-[12.5px] text-muted">{a.ruleNames}</div>
                    </td>
                    <td className="text-right whitespace-nowrap">
                      <ScoreBar value={a.modelScore} /> <Tag value={a.status} className="ml-2" />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <Loading />
          )}
          {risk.data && !risk.data.cases.length && !risk.data.alerts.length ? <Empty>No alerts or cases.</Empty> : null}
        </Section>

        <Section title="Source records" aside="what entity resolution linked" flush>
          {records.data ? (
            <div className="overflow-x-auto">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Record</th>
                    <th>Name as entered</th>
                    <th>Born</th>
                    <th>Address</th>
                  </tr>
                </thead>
                <tbody>
                  {records.data.data.map((r) => (
                    <tr key={r.sourceRecordId}>
                      <td>
                        {r.sourceRecordId}
                        <div className="text-[12.5px] text-muted">
                          {SOURCE_SYSTEM[r.sourceSystem ?? ""] ?? r.sourceSystem}
                        </div>
                      </td>
                      <td>{r.nameRaw}</td>
                      <td className="whitespace-nowrap">{r.dob ?? "–"}</td>
                      <td className="text-[13.5px]">{[r.addressLine, r.city, r.state].filter(Boolean).join(", ")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <Loading />
          )}
        </Section>
      </div>

      <Section
        title="Recent transactions"
        aside={`latest ${txns.data?.data.length ?? 0} of ${num(e.txnCount)}`}
        flush
        className="mt-5"
      >
        {txns.data ? (
          <div className="max-h-[520px] overflow-auto">
            <table className="data-table">
              <thead className="sticky top-0 bg-sheet">
                <tr>
                  <th>Posted</th>
                  <th>Channel</th>
                  <th className="num">Amount</th>
                  <th>Counterparty</th>
                  <th>Account</th>
                  <th>Memo</th>
                </tr>
              </thead>
              <tbody>
                {txns.data.data.map((t) => (
                  <tr key={t.txnId}>
                    <td className="whitespace-nowrap">{dateTime(t.postedAt)}</td>
                    <td className="whitespace-nowrap">
                      {t.channel} {t.direction === "CR" ? "in" : "out"}
                    </td>
                    <td className="num whitespace-nowrap">{money(t.amount, 2)}</td>
                    <td>
                      {t.counterpartyEntityId ? (
                        <Link href={`/entities/${t.counterpartyEntityId}`} className="hover:underline">
                          {t.counterpartyName}
                        </Link>
                      ) : (
                        (t.counterpartyName ?? "–")
                      )}
                      {t.highRiskJurisdiction ? (
                        <Tag value="HIGH" label={t.counterpartyCountry ?? "High risk"} className="ml-1.5" />
                      ) : null}
                    </td>
                    <td className="text-[13.5px] text-muted">{t.accountId}</td>
                    <td className="max-w-[16rem] text-[13px] break-words text-muted">{t.memo}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Loading />
        )}
      </Section>
    </>
  );
}
