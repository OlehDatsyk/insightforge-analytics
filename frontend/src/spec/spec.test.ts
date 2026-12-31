import { describe, expect, it } from "vitest";
import type { ChartData, Column } from "~/api/types";
import { asTable, withBand } from "~/charts/theme";
import { changeType, firstDraft } from "~/pages/ChartBuilder";
import { defaults, metricLabel } from "./labels";
import { usable } from "./pickers";

const column = (name: string, dtype: string, role: string, more: Partial<Column> = {}): Column => ({
  position: 0, name, dtype, role, missing: 0, invalid: 0, distinct: 5, profile: {}, averaged: false, ...more,
});
const shop = {
  columns: [
    column("Order ID", "integer", "identifier"),
    column("Day", "date", "date", { profile: { min: "2023-01-01", max: "2025-12-31" } }),
    column("Region", "text", "category"),
    column("Price", "decimal", "measure", { averaged: true }),
    column("Revenue", "decimal", "measure"),
  ],
};

it("chooses sensible defaults", () => {
  expect(defaults(shop.columns)).toMatchObject({ metric: { agg: "sum", column: "Revenue" }, grain: "month", date: { name: "Day" }, category: { name: "Region" } });
  expect(defaults([column("Price", "decimal", "measure", { averaged: true })]).metric).toEqual({ agg: "mean", column: "Price" });
  expect(defaults([column("Name", "text", "text")]).metric).toEqual({ agg: "count", column: null });
  expect(metricLabel({ agg: "count", column: null })).toBe("Number of rows");
});

describe("changing the kind of chart", () => {
  const types = ["bar", "line", "area", "pie", "scatter", "histogram", "table", "kpi"] as const;
  it("always leads to a complete chart", () => {
    for (const from of types)
      for (const to of types) {
        const draft = changeType(changeType(firstDraft(shop), from, shop), to, shop);
        expect(draft.type).toBe(to);
        if (["bar", "line", "area", "pie"].includes(to)) expect(draft.x && draft.metrics?.length).toBeTruthy();
        if (to === "pie") expect(["sum", "count"]).toContain(draft.metrics![0]!.agg);
        if (to === "scatter") expect(draft.x && draft.y).toBeTruthy();
        if (to === "kpi") expect(draft.metrics).toHaveLength(1);
        if (to === "table") expect(draft.columns?.length || draft.x).toBeTruthy();
      }
  });

  it("keeps the filters", () => {
    const filters = [{ column: "Region", op: "eq" as const, values: ["North"] }];
    for (const type of types) expect(changeType({ ...firstDraft(shop), filters }, type, shop).filters).toEqual(filters);
  });
});

it("ignores filters that are not finished", () => {
  const done = [{ column: "Region", op: "in" as const, values: ["North"] }, { column: "Day", op: "is_missing" as const, values: [] }];
  expect(usable([...done, { column: "Region", op: "in", values: [] }, { column: "Day", op: "between", values: ["2025-01-01", ""] }])).toEqual(done);
});

describe("chart values as a table", () => {
  const base: ChartData = { type: "bar", x: { label: "Region", kind: "category", grain: null }, series: [{ key: "s0", label: "Total Revenue", kind: "number" }], rows: [{ label: "North", s0: 5, share: 100 }] };
  it("has the same values", () => {
    expect(asTable(base).columns.map((c) => c.label)).toEqual(["Region", "Total Revenue"]);
    expect(asTable({ ...base, type: "pie" }).columns.map((c) => c.label)).toEqual(["Region", "Total Revenue", "Share"]);
    expect(asTable({ ...base, type: "forecast" }).columns.map((c) => c.label)).toEqual(["Region", "Total Revenue", "Low", "High"]);
  });
  it("draws a range only where there is a forecast", () => {
    expect(withBand([{ label: "Jan" }, { label: "Feb", low: 1, high: 3 }]).map((row) => row.band)).toEqual([null, [1, 3]]);
  });
});
