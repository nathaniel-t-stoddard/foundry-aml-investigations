"use client";

import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { useState } from "react";
import { type LineageEdge, LineageGraph, type LineageNode } from "@/components/charts/LineageGraph";
import { PageHeader } from "@/components/ui/PageHeader";
import { Section } from "@/components/ui/Section";
import { ErrorState, Loading } from "@/components/ui/States";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dateTime, num } from "@/lib/format";

interface Check {
  name: string;
  target: string;
  on_error: "FAIL" | "WARN";
  passed: boolean;
  message: string;
}
interface Run {
  transform: string;
  outputs: string[];
  status: string;
  incremental: boolean;
  rows_in: number;
  rows_out: number;
  duration_ms: number;
  checks: Check[];
  error: string | null;
}
interface Build {
  build_id: string;
  started_at: string;
  finished_at: string;
  status: string;
  runs: Run[];
}
interface Dataset {
  path: string;
  transactions: number;
  rows: number;
  lastTransaction: { type: string; committed_at?: string } | null;
}

export default function PipelinePage() {
  const { ready } = useAuth();
  const builds = useQuery<{ data: Build[] }>({
    queryKey: ["builds"],
    queryFn: () => api("/api/pipeline/builds"),
    enabled: ready,
  });
  const lineage = useQuery<{ nodes: LineageNode[]; edges: LineageEdge[] }>({
    queryKey: ["lineage"],
    queryFn: () => api("/api/pipeline/lineage"),
    enabled: ready,
  });
  const datasets = useQuery<{ data: Dataset[] }>({
    queryKey: ["datasets"],
    queryFn: () => api("/api/pipeline/datasets"),
    enabled: ready,
  });
  const [buildIdx, setBuildIdx] = useState(0);
  const build = builds.data?.data[buildIdx];
  const checks = build?.runs.flatMap((r) => r.checks) ?? [];
  const failedChecks = checks.filter((c) => !c.passed);

  return (
    <div className="mx-auto max-w-[1500px]">
      <PageHeader title="Pipeline">
        Extracts from core banking, digital onboarding, the card platform and treasury are standardised, resolved into
        customers with Splink, turned into network features and alerts, and published as the datasets behind each object
        type. Transforms are written against the Foundry transforms API and run here on a local Polars runtime.
      </PageHeader>
      {builds.error ? <ErrorState error={builds.error} /> : null}

      <div className="grid gap-4 xl:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]">
        <Section
          title="Build"
          aside={
            builds.data && builds.data.data.length > 1 ? (
              <select
                aria-label="Build"
                value={buildIdx}
                onChange={(e) => setBuildIdx(Number(e.target.value))}
                className="h-7 rounded-[4px] border border-rule bg-sheet px-1.5 text-[13px] text-ink"
              >
                {builds.data.data.map((b, i) => (
                  <option key={b.build_id} value={i}>
                    {dateTime(b.started_at)} {i === 0 ? "(latest)" : ""}
                  </option>
                ))}
              </select>
            ) : null
          }
          flush
        >
          {!build ? (
            <div className="px-4">
              <Loading />
            </div>
          ) : (
            <>
              <div className="flex flex-wrap gap-x-8 gap-y-2 border-b border-rule px-4 py-3 text-[14px]">
                <div>
                  <span
                    className={build.status === "SUCCEEDED" ? "font-semibold text-clear" : "font-semibold text-risk"}
                  >
                    {build.status === "SUCCEEDED" ? "Succeeded" : build.status}
                  </span>
                </div>
                <div>
                  {build.runs.length} transforms, {build.runs.filter((r) => r.incremental).length} incremental
                </div>
                <div>
                  {checks.length - failedChecks.length} of {checks.length} checks passed
                </div>
                <div>
                  {num((new Date(build.finished_at).getTime() - new Date(build.started_at).getTime()) / 1000, 2)} s
                </div>
              </div>
              <div className="max-h-[520px] overflow-y-auto">
                <table className="data-table text-[13.5px]">
                  <thead className="sticky top-0 bg-sheet">
                    <tr>
                      <th>Transform</th>
                      <th>Mode</th>
                      <th className="num">Rows in</th>
                      <th className="num">Rows out</th>
                      <th className="num">ms</th>
                      <th>Checks</th>
                    </tr>
                  </thead>
                  <tbody>
                    {build.runs.map((r) => {
                      const failed = r.checks.filter((c) => !c.passed);
                      return (
                        <tr key={r.transform} title={r.outputs.join(", ")}>
                          <td className="font-medium">{r.transform.split(".").pop()}</td>
                          <td className={r.incremental ? "text-ink-2" : "text-muted"}>
                            {r.incremental ? "incremental" : "snapshot"}
                          </td>
                          <td className="num">{num(r.rows_in)}</td>
                          <td className="num">{num(r.rows_out)}</td>
                          <td className="num">{num(r.duration_ms, 1)}</td>
                          <td className={clsx(failed.length ? "text-watch" : "text-clear")}>
                            {failed.length
                              ? failed.map((c) => `${c.name}: ${c.message}`).join("; ")
                              : `${r.checks.length} passed`}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </Section>
        <Section title="Datasets" aside="transactions per dataset" flush>
          {!datasets.data ? (
            <div className="px-4">
              <Loading />
            </div>
          ) : (
            <div className="max-h-[590px] overflow-y-auto">
              <table className="data-table text-[13.5px]">
                <thead className="sticky top-0 bg-sheet">
                  <tr>
                    <th>Path</th>
                    <th className="num">Rows</th>
                    <th className="num">Txns</th>
                    <th>Last</th>
                  </tr>
                </thead>
                <tbody>
                  {datasets.data.data.map((d) => (
                    <tr key={d.path}>
                      <td>{d.path.replace("/AmlInvestigations/", "")}</td>
                      <td className="num">{num(d.rows)}</td>
                      <td className="num">{d.transactions}</td>
                      <td className="text-muted">{d.lastTransaction?.type?.toLowerCase() ?? "–"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Section>
      </div>
      <Section
        className="mt-4"
        title="Lineage"
        aside="raw, clean, enriched, ontology; hover a dataset to trace its inputs"
      >
        {lineage.data ? <LineageGraph nodes={lineage.data.nodes} edges={lineage.data.edges} /> : <Loading />}
      </Section>
    </div>
  );
}
