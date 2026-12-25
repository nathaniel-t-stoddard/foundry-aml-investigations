"use client";

import clsx from "clsx";
import Link from "next/link";
import { useState } from "react";
import { useUi } from "@/components/shell/ui-context";
import { Button } from "@/components/ui/Button";
import { PageHeader } from "@/components/ui/PageHeader";
import { ScoreBar } from "@/components/ui/ScoreBar";
import { Section } from "@/components/ui/Section";
import { Empty, ErrorState, ListLoading, Pending } from "@/components/ui/States";
import { Tag } from "@/components/ui/Tag";
import { date, num } from "@/lib/format";
import { PERSONA_LABEL } from "@/lib/labels";
import { useAggregate, useSearch } from "@/lib/ontology/hooks";
import type { ScreeningHit } from "@/lib/ontology/types";

const VIEWS = {
  open: { label: "Open", where: { status: "OPEN" } },
  resolved: { label: "Resolved", where: { status: { $in: ["CONFIRMED_MATCH", "FALSE_POSITIVE"] } } },
  cleared: { label: "Auto-cleared", where: { status: "AUTO_CLEARED" } },
} as const;

const RESULT: Record<string, { label: string; tone: "risk" | "watch" | "clear" | "neutral" }> = {
  MATCH: { label: "Matches", tone: "risk" },
  NEAR: { label: "Close", tone: "watch" },
  MISMATCH: { label: "Differs", tone: "clear" },
  UNKNOWN: { label: "Not on file", tone: "neutral" },
};

function Compare({ hit }: { hit: ScreeningHit }) {
  const row = (label: string, subject: React.ReactNode, listed: React.ReactNode, result?: string | null) => (
    <tr>
      <th scope="row" className="w-32 py-2 pr-3 text-left align-top text-[13.5px] font-normal text-muted">
        {label}
      </th>
      <td className="py-2 pr-3 align-top">{subject ?? "–"}</td>
      <td className="py-2 pr-3 align-top">{listed ?? "–"}</td>
      <td className="py-2 text-right align-top">
        {result ? <Tag tone={RESULT[result]?.tone ?? "neutral"} label={RESULT[result]?.label ?? result} /> : null}
      </td>
    </tr>
  );
  return (
    <table className="w-full border-y border-rule-soft text-[14.5px]">
      <thead>
        <tr className="text-left text-[13px] text-muted">
          <th />
          <th className="py-2 font-medium">{hit.subjectKind === "COUNTERPARTY" ? "Counterparty" : "Customer"}</th>
          <th className="py-2 font-medium">Watchlist entry {hit.uid}</th>
          <th />
        </tr>
      </thead>
      <tbody className="divide-y divide-rule-soft">
        {row(
          "Name",
          <span className="font-serif text-[16px]">{hit.subjectName}</span>,
          <span className="font-serif text-[16px]">
            {hit.listedName}
            {hit.listedName !== hit.primaryName ? (
              <span className="block text-[13px] text-muted">alias of {hit.primaryName}</span>
            ) : null}
          </span>,
        )}
        <tr>
          <th scope="row" className="w-32 py-2 pr-3 text-left align-top text-[13.5px] font-normal text-muted">
            Name similarity
          </th>
          <td colSpan={3} className="py-2 align-top">
            <ScoreBar value={hit.nameScore} />
          </td>
        </tr>
        {row("Date of birth", hit.subjectDob, hit.listedDob, hit.dobResult)}
        {row("Country", hit.subjectCountry, hit.nationality, hit.countryResult)}
        {row("Listed under", null, `${hit.program ?? "–"} (${(hit.entryType ?? "").toLowerCase()})`)}
      </tbody>
    </table>
  );
}

function HitDetail({ hit }: { hit: ScreeningHit }) {
  const { openAction } = useUi();
  return (
    <div className="space-y-5 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="doc-title text-[23px]">
            {hit.entityId ? (
              <Link href={`/entities/${hit.entityId}`} className="hover:underline">
                {hit.subjectName}
              </Link>
            ) : (
              hit.subjectName
            )}
          </h2>
          <p className="mt-1 text-[13.5px] text-muted">
            {hit.hitId}. Screening score {hit.screeningScore?.toFixed(2)}: name similarity, adjusted by date of birth
            and country.
          </p>
        </div>
        <div className="flex gap-2">
          <Tag value={hit.recommendation} />
          <Tag value={hit.status} />
        </div>
      </div>
      <Compare hit={hit} />
      {hit.status === "OPEN" ? (
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="primary"
            onClick={() => openAction({ action: "resolveScreeningHit", prefill: { hit: hit.hitId }, locked: ["hit"] })}
          >
            Resolve this hit
          </Button>
          <span className="text-[13px] text-muted">
            A confirmed match raises the customer's KYC risk to high. A false positive is kept with its justification
            for audit.
          </span>
        </div>
      ) : hit.resolvedBy ? (
        <p className="text-[14px]">
          Resolved by {PERSONA_LABEL[hit.resolvedBy] ?? hit.resolvedBy} on {date(hit.resolvedAt)}: {hit.resolutionNote}
        </p>
      ) : (
        <p className="text-[14px] text-muted">
          Cleared automatically: the date of birth or country on file rules the listed party out.
        </p>
      )}
    </div>
  );
}

export default function ScreeningPage() {
  const [view, setView] = useState<keyof typeof VIEWS>("open");
  const [selected, setSelected] = useState<string | null>(null);
  const hits = useSearch("ScreeningHit", {
    where: VIEWS[view].where,
    orderBy: { screeningScore: "desc" },
    pageSize: 200,
  });
  const counts = useAggregate("ScreeningHit", ["status"]);
  const rows = hits.data?.data ?? [];
  const hit = rows.find((h) => h.hitId === selected) ?? rows[0];
  const count = (s: string) => Number(counts.data?.find((r) => r.group.status === s)?.$count ?? 0);
  return (
    <>
      <PageHeader title="Watchlist screening">
        <p aria-busy={counts.isPending}>
          Customers and payment counterparties are screened against a fictional sanctions-style list.{" "}
          {/* Placeholders while loading keep the line count, so the grid below does not shift. */}
          {counts.data || counts.isPending ? (
            <>
              {counts.data ? num(count("AUTO_CLEARED")) : <Pending ch={3} />} of{" "}
              {counts.data ? num(counts.data.reduce((a, r) => a + Number(r.$count ?? 0), 0)) : <Pending ch={3} />} name
              hits were cleared automatically because the date of birth or country rules them out;{" "}
              {counts.data ? num(count("OPEN")) : <Pending ch={2} />} need a person to decide.
            </>
          ) : null}
        </p>
      </PageHeader>
      <div className="grid gap-5 lg:grid-cols-[minmax(0,4fr)_minmax(0,5fr)]">
        <Section
          title="Hits"
          flush
          aside={
            <fieldset className="flex gap-1" aria-label="Show hits">
              {(Object.keys(VIEWS) as (keyof typeof VIEWS)[]).map((v) => (
                <button
                  key={v}
                  type="button"
                  aria-pressed={view === v}
                  onClick={() => {
                    setView(v);
                    setSelected(null);
                  }}
                  className={clsx(
                    "rounded-[4px] px-2 py-0.5 text-[13px]",
                    view === v ? "bg-ink text-white" : "text-ink-2 hover:bg-rule-soft",
                  )}
                >
                  {VIEWS[v].label}
                </button>
              ))}
            </fieldset>
          }
        >
          {hits.isPending ? <ListLoading /> : null}
          {hits.error ? <ErrorState error={hits.error} /> : null}
          {hits.data && !rows.length ? <Empty>Nothing here.</Empty> : null}
          {rows.length ? (
            <div className="max-h-[calc(100dvh-15rem)] overflow-y-auto">
              <table className="data-table" aria-label="Screening hits">
                <thead className="sticky top-0 bg-sheet">
                  <tr>
                    <th>Screened party</th>
                    <th>Listed as</th>
                    <th>Score</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((h) => (
                    <tr
                      key={h.hitId}
                      className="queue-row"
                      aria-selected={h.hitId === hit?.hitId}
                      tabIndex={0}
                      onClick={() => setSelected(h.hitId)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          setSelected(h.hitId);
                        }
                      }}
                    >
                      <td>
                        <div className="font-medium">{h.subjectName}</div>
                        <div className="text-[12.5px] text-muted">
                          {h.subjectKind === "COUNTERPARTY" ? "Counterparty" : "Customer"}
                        </div>
                      </td>
                      <td>{h.listedName}</td>
                      <td className="whitespace-nowrap">
                        <ScoreBar value={h.screeningScore} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </Section>
        <section className="sheet min-w-0" aria-label="Selected hit">
          {hit ? <HitDetail hit={hit} /> : <Empty>Select a hit.</Empty>}
        </section>
      </div>
    </>
  );
}
