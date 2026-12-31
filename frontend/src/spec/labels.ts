import type { Aggregation, ChartSpec, Column, Filter, Grain, Metric, Op } from "~/api/types";
import type { Option } from "~/ui/forms";

export const AGGREGATIONS: Record<Aggregation, string> = {
  sum: "Total", mean: "Average", median: "Median", min: "Lowest", max: "Highest", std: "Standard deviation", count: "Count", distinct: "Different values",
};
export const GRAINS: Record<Grain, string> = { day: "Day", week: "Week", month: "Month", quarter: "Quarter", year: "Year" };
export const CHARTS: Record<ChartSpec["type"], string> = {
  bar: "Bars", line: "Lines", area: "Area", pie: "Ring", scatter: "Scatter", histogram: "Histogram", table: "Table", kpi: "KPI card",
};
export const FILTERS: Record<Filter["op"], string> = {
  eq: "is", ne: "is not", in: "is one of", not_in: "is not one of", gt: "is more than", gte: "is at least", lt: "is less than", lte: "is at most",
  between: "is between", contains: "contains", is_missing: "is missing", not_missing: "is not missing",
};
export const OPERATIONS: Record<Op, { name: string; about: string }> = {
  summary: { name: "Overview", about: "Totals, averages and spread of every number column" },
  aggregate: { name: "Totals and groups", about: "Add up, average or count, per group or over time" },
  compare_groups: { name: "Compare groups", about: "Which region, product or channel does best" },
  compare_periods: { name: "Compare periods", about: "The latest complete period against the one before" },
  trend: { name: "Trend", about: "Whether a value rises or falls over time" },
  anomalies: { name: "Unusual periods", about: "Days, weeks or months that stand out" },
  outliers: { name: "Outliers", about: "Single rows with unusual values" },
  correlation: { name: "Correlation", about: "Which numbers move together" },
  distribution: { name: "Distribution", about: "How the values of a column are spread" },
  forecast: { name: "Forecast", about: "Expected values with a range and a check on past data" },
  quality: { name: "Data quality", about: "Missing values, invalid values and duplicate rows" },
};

export const options = <T extends string>(labels: Record<T, string>, only?: T[]): Option[] =>
  (only ?? (Object.keys(labels) as T[])).map((value) => ({ value, label: labels[value] }));

export const isNumber = (column: Column) => column.dtype === "integer" || column.dtype === "decimal";
export const isDate = (column: Column) => column.dtype === "date" || column.dtype === "datetime";
export const names = (columns: Column[]): Option[] => columns.map((c) => ({ value: c.name, label: c.name }));

export function metricLabel(metric: Metric): string {
  if (!metric.column) return "Number of rows";
  const words: Record<Aggregation, string> = { ...AGGREGATIONS, count: "Count of", std: "Standard deviation of", distinct: "Distinct values of" };
  return `${words[metric.agg]} ${metric.column}`;
}

/** A sensible first choice for a new chart or analysis. */
export function defaults(columns: Column[]) {
  const measures = columns.filter((c) => c.role === "measure");
  const preferred = measures.find((c) => /revenue|sales|amount|total|profit|income/i.test(c.name)) ?? measures.find((c) => !c.averaged) ?? measures[0];
  const metric: Metric = preferred ? { agg: preferred.averaged ? "mean" : "sum", column: preferred.name } : { agg: "count", column: null };
  const date = columns.find(isDate);
  const category = columns.find((c) => c.role === "category" && c.distinct > 1 && c.distinct <= 50) ?? columns.find((c) => c.role === "category");
  return { metric, measure: preferred, measures, date, category, grain: grainFor(date) };
}

export function grainFor(date: Column | undefined): Grain {
  const { min, max } = (date?.profile ?? {}) as { min?: string; max?: string };
  if (!min || !max) return "month";
  const days = (Date.parse(max.slice(0, 10)) - Date.parse(min.slice(0, 10))) / 86_400_000;
  return days <= 45 ? "day" : days <= 200 ? "week" : days <= 3650 ? "month" : "year";
}
