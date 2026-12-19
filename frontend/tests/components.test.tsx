import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { rulesOrder } from "@/app/AlertQueue";
import { NarrativeView } from "@/components/case/NarrativeView";
import { layout } from "@/components/charts/NetworkGraph";
import { Tag } from "@/components/ui/Tag";
import { blocks, citedLabels, dollarSpans, expandGroup, isHeading, segment, ungroundedValues } from "@/lib/citations";
import type { Alert } from "@/lib/ontology/types";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

afterEach(cleanup);

describe("citations", () => {
  it("reads single, grouped and ranged citations the way the validator does", () => {
    expect(expandGroup("E3")).toEqual(["E3"]);
    expect(expandGroup("E3, E5")).toEqual(["E3", "E5"]);
    expect(expandGroup("E3-E6")).toEqual(["E3", "E4", "E5", "E6"]);
    expect([...citedLabels("A [E1]. B [E2, E4-E5].")]).toEqual(["E1", "E2", "E4", "E5"]);
    const parts = segment("Received $9,500 in cash [E4, E5].");
    expect(parts).toEqual([
      { kind: "text", text: "Received $9,500 in cash " },
      { kind: "cite", raw: "[E4, E5]", labels: ["E4", "E5"] },
      { kind: "text", text: "." },
    ]);
  });

  it("does not count headings as paragraphs", () => {
    const b = blocks("Subject:\n\nDana Ortiz [E1].\n\nRed flags:\n\nCash [E2].");
    expect(b.filter((x) => !isHeading(x))).toEqual(["Dana Ortiz [E1].", "Cash [E2]."]);
    // a short line ending in a colon is still a statement if it carries an amount or a citation
    expect(isHeading("Received $987,654.00 in cash [E1]. Details:")).toBe(false);
    expect(isHeading("Totals [E3]:")).toBe(false);
  });

  it("finds dollar figures, scaled ones included, and the amounts a validator rejected", () => {
    expect(dollarSpans("$65,550.00 and $1.2 million and $45k").map((s) => s.value)).toEqual([65550, 1_200_000, 45_000]);
    expect(ungroundedValues(["$65,550.00 does not match the evidence cited in this paragraph."])).toEqual([65550]);
  });
});

describe("NarrativeView", () => {
  const narrative = "Subject:\n\nDana Ortiz is a customer [E1].\n\nShe received $9,999.00 in cash [E2, E3].";

  it("numbers paragraphs like the validator, marks problems and rejected amounts", () => {
    const { container } = render(
      <NarrativeView
        narrative={narrative}
        issues={[
          {
            code: "UNGROUNDED_AMOUNT",
            severity: "ERROR",
            message: "$9,999.00 does not match the evidence cited in this paragraph.",
            paragraph: 2,
          },
        ]}
        marked={new Set()}
        onPoint={() => {}}
        onOpen={() => {}}
      />,
    );
    expect(screen.getByRole("heading", { name: "Subject" })).toBeTruthy();
    expect(screen.getByText("Paragraph 2, 1 problem")).toBeTruthy();
    expect(container.querySelector(".ungrounded")?.textContent).toBe("$9,999.00");
  });

  it("reports the exhibits a citation points at and highlights tags citing a marked exhibit", () => {
    const onPoint = vi.fn();
    render(
      <NarrativeView narrative={narrative} issues={[]} marked={new Set(["E3"])} onPoint={onPoint} onOpen={() => {}} />,
    );
    const tag = screen.getByRole("button", { name: "Cites E2, E3" });
    fireEvent.focus(tag);
    expect(onPoint).toHaveBeenCalledWith(["E2", "E3"]);
    expect(tag.className).toContain("marked");
    expect(screen.getByRole("button", { name: "Cites E1" }).className).not.toContain("marked");
  });
});

describe("Tag", () => {
  it("always shows the status word", () => {
    render(<Tag value="PENDING_APPROVAL" />);
    expect(screen.getByText("Awaiting approval")).toBeTruthy();
  });
});

describe("rules-only ordering", () => {
  it("orders by rule severity, then by money received", () => {
    const a = (alertId: string, ruleScore: number, totalIn: number) => ({ alertId, ruleScore, totalIn }) as Alert;
    const ranks = rulesOrder([a("low", 2, 900_000), a("high", 9, 10), a("mid-more", 5, 5000), a("mid-less", 5, 100)]);
    expect([...ranks.entries()].sort((x, y) => x[1] - y[1]).map(([id]) => id)).toEqual([
      "high",
      "mid-more",
      "mid-less",
      "low",
    ]);
  });
});

describe("network layout", () => {
  it("is deterministic and keeps the focus customer at the centre", () => {
    const nodes = [
      { id: "ENT-1", kind: "ENTITY" as const, label: "Focus", focus: true },
      { id: "X1", kind: "COUNTERPARTY" as const, label: "Payee", focus: false },
      { id: "ENT-2", kind: "ENTITY" as const, label: "Other", focus: false },
    ];
    const edges = [
      { flowId: "a", sourceId: "ENT-1", targetId: "X1", amount: 100, txnCount: 1 },
      { flowId: "b", sourceId: "ENT-2", targetId: "ENT-1", amount: 50, txnCount: 2 },
    ];
    const one = layout(nodes, edges);
    const two = layout(nodes, edges);
    expect(one.nodes.map((n) => [n.x, n.y])).toEqual(two.nodes.map((n) => [n.x, n.y]));
    expect(one.edges).toHaveLength(2);
    const focus = one.nodes.find((n) => n.focus)!;
    const others = one.nodes.filter((n) => !n.focus);
    expect(others.every((n) => Math.hypot(n.x - focus.x, n.y - focus.y) > 10)).toBe(true);
  });
});
