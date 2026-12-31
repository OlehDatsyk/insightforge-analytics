import { useQuery } from "@tanstack/react-query";
import { Plus, X } from "lucide-react";
import { useState } from "react";
import { api } from "~/api/client";
import type { Aggregation, Column, DatasetDetail, Filter, Metric } from "~/api/types";
import { useSettled } from "~/lib/hooks";
import { useWorkspace } from "~/lib/session";
import { Button, IconButton } from "~/ui/basics";
import { Checkbox, Input, Select } from "~/ui/forms";
import { AGGREGATIONS, FILTERS, isDate, isNumber, names, options } from "./labels";

/** What can be calculated for a column. */
function allowed(column: Column | undefined): Aggregation[] {
  if (!column) return ["count"];
  if (isNumber(column)) return ["sum", "mean", "median", "min", "max", "std", "count", "distinct"];
  return isDate(column) ? ["count", "distinct", "min", "max"] : ["count", "distinct"];
}

export function MetricPicker({ columns, value, onChange, only, label = "Value" }: { columns: Column[]; value: Metric; onChange: (metric: Metric) => void; only?: Aggregation[]; label?: string }) {
  const column = columns.find((c) => c.name === value.column);
  const choices = allowed(column).filter((agg) => !only || only.includes(agg));
  return (
    <div className="grid grid-cols-2 gap-2">
      <Select
        label={label}
        value={value.column ?? ""}
        placeholder="Number of rows"
        options={names(columns.filter((c) => !only || allowed(c).some((agg) => only.includes(agg))))}
        onChange={(event) => {
          const next = columns.find((c) => c.name === event.target.value);
          if (!next) return onChange({ agg: "count", column: null });
          const usual: Aggregation = isNumber(next) ? (next.averaged ? "mean" : "sum") : "distinct";
          const possible = allowed(next).filter((agg) => !only || only.includes(agg));
          onChange({ column: next.name, agg: possible.includes(usual) ? usual : possible[0]! });
        }}
      />
      <Select label="Calculation" value={value.agg} disabled={!column} options={options(AGGREGATIONS, choices)} onChange={(event) => onChange({ ...value, agg: event.target.value as Aggregation })} />
    </div>
  );
}

const operators = (column: Column): Filter["op"][] => {
  if (column.dtype === "boolean") return ["eq", "is_missing", "not_missing"];
  if (isNumber(column) || isDate(column)) return ["between", "gte", "lte", "gt", "lt", "eq", "ne", "is_missing", "not_missing"];
  return ["in", "not_in", "contains", "is_missing", "not_missing"];
};
const emptyValues = (op: Filter["op"]): Filter["values"] => (op === "between" ? ["", ""] : ["in", "not_in", "is_missing", "not_missing"].includes(op) ? [] : [""]);

/** Filters that are not filled in completely are ignored until they are. */
export const usable = (filters: Filter[]): Filter[] =>
  filters.filter((f) => ["is_missing", "not_missing"].includes(f.op) || (f.values?.length && f.values.every((v) => v !== "")));

export function FilterEditor({ dataset, value, onChange }: { dataset: DatasetDetail; value: Filter[]; onChange: (filters: Filter[]) => void }) {
  const change = (index: number, filter: Filter) => onChange(value.map((old, i) => (i === index ? filter : old)));
  return (
    <fieldset className="space-y-2">
      <legend className="mb-1 text-[0.9rem] font-medium">Filters</legend>
      {value.map((filter, index) => {
        const column = dataset.columns.find((c) => c.name === filter.column);
        if (!column) return null;
        return (
          <div key={index} className="rounded-lg border border-line bg-canvas p-2.5">
            <div className="grid grid-cols-[1fr_1fr_auto] items-center gap-2">
              <Select
                hideLabel
                label="Column to filter"
                value={filter.column}
                options={names(dataset.columns)}
                onChange={(event) => {
                  const next = dataset.columns.find((c) => c.name === event.target.value)!;
                  const op = operators(next)[0]!;
                  change(index, { column: next.name, op, values: emptyValues(op) });
                }}
              />
              <Select
                hideLabel
                label="Condition"
                value={filter.op}
                options={options(FILTERS, operators(column).includes(filter.op) ? operators(column) : [filter.op, ...operators(column)])}
                onChange={(event) => change(index, { ...filter, op: event.target.value as Filter["op"], values: emptyValues(event.target.value as Filter["op"]) })}
              />
              <IconButton label={`Remove the filter for ${filter.column}`} icon={X} onClick={() => onChange(value.filter((_, i) => i !== index))} />
            </div>
            <FilterValues dataset={dataset} column={column} filter={filter} onChange={(values) => change(index, { ...filter, values })} />
          </div>
        );
      })}
      <Button
        small
        icon={Plus}
        onClick={() => {
          const column = dataset.columns.find((c) => c.role === "category") ?? dataset.columns[0]!;
          const op = operators(column)[0]!;
          onChange([...value, { column: column.name, op, values: emptyValues(op) }]);
        }}
      >
        Add filter
      </Button>
    </fieldset>
  );
}

function FilterValues({ dataset, column, filter, onChange }: { dataset: DatasetDetail; column: Column; filter: Filter; onChange: (values: Filter["values"]) => void }) {
  const values = filter.values ?? [];
  if (filter.op === "is_missing" || filter.op === "not_missing") return null;
  if (filter.op === "in" || filter.op === "not_in") return <ValueList dataset={dataset} column={column} chosen={values} onChange={onChange} />;
  if (column.dtype === "boolean")
    return (
      <div className="mt-2">
        <Select hideLabel label="Filter value" placeholder="Choose…" value={String(values[0] ?? "")} options={[{ value: "true", label: "Yes" }, { value: "false", label: "No" }]} onChange={(event) => onChange([event.target.value === "" ? "" : event.target.value === "true"])} />
      </div>
    );
  const type = isDate(column) ? "date" : isNumber(column) ? "number" : "text";
  return (
    <div className="mt-2 flex items-center gap-2">
      {values.map((item, index) => (
        <div key={index} className="grow">
          <Input
            hideLabel
            label={values.length === 2 ? (index ? "To" : "From") : "Filter value"}
            type={type}
            step="any"
            value={String(item)}
            onChange={(event) => {
              const text = event.target.value;
              onChange(values.map((old, i) => (i === index ? (type === "number" && text !== "" ? Number(text) : text) : old)));
            }}
          />
        </div>
      ))}
    </div>
  );
}

function ValueList({ dataset, column, chosen, onChange }: { dataset: DatasetDetail; column: Column; chosen: NonNullable<Filter["values"]>; onChange: (values: Filter["values"]) => void }) {
  const ws = useWorkspace();
  const [search, setSearch] = useState("");
  const term = useSettled(search);
  const found = useQuery({
    queryKey: [ws.id, "values", dataset.id, dataset.processed_at, column.name, term],
    queryFn: ({ signal }) =>
      api.get<{ values: (string | number)[]; more: boolean }>(ws.api(`/datasets/${dataset.id}/values?${new URLSearchParams({ column: column.name, search: term })}`), signal),
    placeholderData: (previous) => previous,
  });
  const shown = [...new Set([...chosen, ...(found.data?.values ?? [])])] as (string | number)[];
  return (
    <div className="mt-2">
      {(column.distinct > 8 || search) && <Input hideLabel label={`Search in ${column.name}`} placeholder="Search…" value={search} onChange={(event) => setSearch(event.target.value)} />}
      <div className="mt-1.5 max-h-44 space-y-1 overflow-auto" role="group" aria-label={`Values of ${column.name}`}>
        {shown.map((item) => (
          <Checkbox key={String(item)} label={String(item)} checked={chosen.includes(item)} onChange={(event) => onChange(event.target.checked ? [...chosen, item] : chosen.filter((v) => v !== item))} />
        ))}
        {found.data?.more && <p className="text-[0.85rem] text-muted">Only the 100 most frequent values are listed. Search to find others.</p>}
        {found.data && !shown.length && <p className="text-muted">No value found.</p>}
      </div>
    </div>
  );
}

/** Used by several pages: a select with the datasets that are ready. */
export function DatasetSelect({ value, onChange, label = "Dataset", disabled }: { value: string; onChange: (id: string) => void; label?: string; disabled?: boolean }) {
  const datasets = useReadyDatasets();
  return (
    <Select
      label={label}
      value={value}
      disabled={disabled}
      placeholder={datasets.isPending ? "Loading…" : "Choose a dataset…"}
      options={(datasets.data ?? []).map((d) => ({ value: d.id, label: d.name }))}
      onChange={(event) => onChange(event.target.value)}
    />
  );
}

export function useReadyDatasets() {
  const ws = useWorkspace();
  return useQuery({
    queryKey: [ws.id, "datasets", "ready"],
    queryFn: ({ signal }) => api.get<{ items: { id: string; name: string }[] }>(ws.api("/datasets?status=ready&sort=newest&page_size=100"), signal),
    select: (page) => page.items,
  });
}

export function useDataset(id: string | undefined) {
  const ws = useWorkspace();
  return useQuery({
    queryKey: [ws.id, "dataset", id],
    enabled: !!id,
    queryFn: ({ signal }) => api.get<DatasetDetail>(ws.api(`/datasets/${id}`), signal),
    refetchInterval: (query) => (["queued", "processing"].includes(query.state.data?.status ?? "") ? 1500 : false),
  });
}
