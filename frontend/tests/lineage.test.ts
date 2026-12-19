import { describe, expect, it } from "vitest";
import { type LineageEdge, type LineageNode, layout } from "@/components/charts/LineageGraph";

const ds = (id: string): LineageNode => ({ id, kind: "dataset", label: id });
const tx = (id: string): LineageNode => ({ id, kind: "transform", label: id });

describe("lineage layout", () => {
  it("puts each medallion layer in its own column", () => {
    const nodes = [
      ds("/AmlInvestigations/raw/a"),
      tx("t1"),
      ds("/AmlInvestigations/clean/a"),
      tx("t2"),
      ds("/AmlInvestigations/ontology/a"),
      ds("/AmlInvestigations/raw/b"),
      tx("t3"),
      ds("/AmlInvestigations/enriched/b"),
    ];
    const edges: LineageEdge[] = [
      { source: "/AmlInvestigations/raw/a", target: "t1" },
      { source: "t1", target: "/AmlInvestigations/clean/a" },
      { source: "/AmlInvestigations/clean/a", target: "t2" },
      { source: "t2", target: "/AmlInvestigations/ontology/a" },
      { source: "/AmlInvestigations/raw/b", target: "t3" },
      { source: "t3", target: "/AmlInvestigations/enriched/b" },
    ];
    const { pos } = layout(nodes, edges);
    const x = (id: string) => pos.get(`/AmlInvestigations/${id}`)?.x;
    expect(x("raw/a")).toBe(0);
    expect(x("raw/b")).toBe(0);
    expect(x("clean/a")).toBeGreaterThan(0);
    expect(x("enriched/b")!).toBeGreaterThan(x("clean/a")!);
    expect(x("ontology/a")!).toBeGreaterThan(x("enriched/b")!);
    expect(pos.has("t1")).toBe(false);
  });

  it("puts every input layer in the first column and resolution between clean and enriched", () => {
    const nodes = [
      "raw/r",
      "reference/watchlist",
      "writeback/er_review_decisions",
      "clean/r",
      "resolution/clusters",
      "enriched/e",
    ].map((p) => ds(`/AmlInvestigations/${p}`));
    const { pos } = layout(nodes, []);
    const x = (id: string) => pos.get(`/AmlInvestigations/${id}`)?.x ?? -1;
    expect(x("reference/watchlist")).toBe(0);
    expect(x("writeback/er_review_decisions")).toBe(0);
    expect(x("clean/r")).toBeLessThan(x("resolution/clusters"));
    expect(x("resolution/clusters")).toBeLessThan(x("enriched/e"));
  });

  it("survives cycles", () => {
    const nodes = [ds("/x/raw/a"), tx("t"), ds("/x/raw/b")];
    const edges = [
      { source: "/x/raw/a", target: "t" },
      { source: "t", target: "/x/raw/a" },
    ];
    expect(() => layout(nodes, edges)).not.toThrow();
  });
});
