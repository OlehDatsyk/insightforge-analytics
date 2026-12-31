import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { api } from "~/api/client";
import type { AiSettings, DatasetDetail, Filter, Grain, ReportOptions, ReportRef } from "~/api/types";
import { useTitle } from "~/lib/hooks";
import { useWorkspace } from "~/lib/session";
import { useSubmit } from "~/lib/useForm";
import { useCharts } from "~/pages/Charts";
import { defaults, GRAINS, isDate, isNumber, names, options } from "~/spec/labels";
import { DatasetSelect, FilterEditor, usable, useDataset, useReadyDatasets } from "~/spec/pickers";
import { Button, Empty, Failure, LinkButton, Loading, Note, PageHeader } from "~/ui/basics";
import { Checkbox, Input, Select } from "~/ui/forms";

export function NewReport() {
  const ws = useWorkspace();
  useTitle("New report");
  const [params, setParams] = useSearchParams();
  const datasets = useReadyDatasets();
  const id = params.get("dataset") ?? datasets.data?.[0]?.id;
  const dataset = useDataset(id);
  const failed = datasets.error ?? dataset.error;
  if (failed) return <Failure error={failed} />;
  if (datasets.data && !datasets.data.length)
    return (
      <>
        <PageHeader title="New report" />
        <Empty title="There is no dataset to report on yet" action={<LinkButton look="primary" to={ws.to("/datasets")}>Go to datasets</LinkButton>}>
          Add a file first.
        </Empty>
      </>
    );
  if (!dataset.data) return <Loading />;
  return <ReportForm key={dataset.data.id} dataset={dataset.data} onDataset={(next) => setParams(next ? { dataset: next } : {})} />;
}

function ReportForm({ dataset, onDataset }: { dataset: DatasetDetail; onDataset: (id: string) => void }) {
  const ws = useWorkspace();
  const client = useQueryClient();
  const navigate = useNavigate();
  const first = defaults(dataset.columns);
  const ai = useQuery({ queryKey: [ws.id, "ai"], queryFn: ({ signal }) => api.get<AiSettings>(ws.api("/ai"), signal) });
  const charts = useCharts();
  const [name, setName] = useState(`${dataset.name} report`.slice(0, 200));
  const [o, setOptions] = useState<Required<ReportOptions>>({
    metric: first.measure?.name ?? null,
    aggregation: first.measure?.averaged ? "mean" : "sum",
    date_column: first.date?.name ?? null,
    grain: first.grain === "day" ? "day" : first.grain,
    group_by: dataset.columns.filter((c) => c.role === "category" && c.distinct > 1 && c.distinct <= 50).slice(0, 2).map((c) => c.name),
    filters: [] as Filter[],
    chart_ids: [],
    include_trend: true,
    include_anomalies: true,
    include_quality: true,
    include_forecast: false,
    include_ai: false,
  });
  const set = (change: Partial<ReportOptions>) => setOptions((old) => ({ ...old, ...change }));
  const form = useSubmit(async () => {
    const report = await api.post<ReportRef>(ws.api("/reports"), { name, dataset_id: dataset.id, options: { ...o, filters: usable(o.filters) } });
    void client.invalidateQueries({ queryKey: [ws.id, "reports"] });
    void client.invalidateQueries({ queryKey: [ws.id, "overview"] });
    navigate(ws.to(`/reports/${report.id}`));
  }, ["name"]);
  const dates = names(dataset.columns.filter(isDate));
  const groups = dataset.columns.filter((c) => !isDate(c) && c.role !== "measure" && c.role !== "identifier");
  const own = charts.data?.filter((c) => c.dataset_id === dataset.id) ?? [];
  const toggle = (list: string[], item: string, on: boolean) => (on ? [...list, item] : list.filter((x) => x !== item));
  return (
    <>
      <PageHeader title="New report">Choose what the report should cover. The values are calculated once and then stay as they are, even if the dataset changes later.</PageHeader>
      <form onSubmit={form.onSubmit} className="card max-w-3xl space-y-6 p-5" aria-label="Report">
        {form.error && <Note tone="bad">{form.error}</Note>}
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label="Name" required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} error={form.errorOf("name")} />
          <DatasetSelect value={dataset.id} onChange={onDataset} />
          <Select
            label="Main value"
            value={o.metric ?? ""}
            placeholder="Number of rows"
            options={names(dataset.columns.filter(isNumber))}
            onChange={(e) => {
              const column = dataset.columns.find((c) => c.name === e.target.value);
              set({ metric: column?.name ?? null, aggregation: column?.averaged ? "mean" : "sum" });
            }}
          />
          <Select
            label="Calculation"
            value={o.aggregation}
            disabled={!o.metric}
            options={[
              { value: "sum", label: "Total" },
              { value: "mean", label: "Average" },
            ]}
            onChange={(e) => set({ aggregation: e.target.value as "sum" | "mean" })}
          />
          {!!dates.length && (
            <>
              <Select label="Date" value={o.date_column ?? ""} placeholder="Not over time" options={dates} onChange={(e) => set({ date_column: e.target.value || null })} />
              <Select label="Period" value={o.grain} disabled={!o.date_column} options={options(GRAINS)} onChange={(e) => set({ grain: e.target.value as Grain })} />
            </>
          )}
        </div>
        {!!groups.length && (
          <fieldset>
            <legend className="mb-1.5 font-medium">Compare by (up to 3)</legend>
            <div className="grid max-h-52 gap-1 overflow-auto sm:grid-cols-2">
              {groups.map((c) => (
                <Checkbox key={c.name} label={c.name} checked={o.group_by.includes(c.name)} disabled={!o.group_by.includes(c.name) && o.group_by.length >= 3} onChange={(e) => set({ group_by: toggle(o.group_by, c.name, e.target.checked) })} />
              ))}
            </div>
          </fieldset>
        )}
        <fieldset>
          <legend className="mb-1.5 font-medium">Sections</legend>
          <div className="space-y-2">
            <Checkbox label="Trend" checked={o.include_trend} disabled={!o.date_column} onChange={(e) => set({ include_trend: e.target.checked })} />
            <Checkbox label="Unusual periods" checked={o.include_anomalies} disabled={!o.date_column} onChange={(e) => set({ include_anomalies: e.target.checked })} />
            <Checkbox label="Data quality" checked={o.include_quality} onChange={(e) => set({ include_quality: e.target.checked })} />
            <Checkbox label="Forecast" hint="Estimates with a range. They are never presented as certain." checked={o.include_forecast} disabled={!o.date_column} onChange={(e) => set({ include_forecast: e.target.checked })} />
            <Checkbox
              label="Interpretations written by AI"
              hint={ai.data?.configured ? "Marked as AI text. Sentences with numbers that are not in the results are removed." : "No AI provider is connected in the workspace settings."}
              checked={o.include_ai}
              disabled={!ai.data?.configured}
              onChange={(e) => set({ include_ai: e.target.checked })}
            />
          </div>
        </fieldset>
        {!!own.length && (
          <fieldset>
            <legend className="mb-1.5 font-medium">Saved charts of this dataset (up to 10)</legend>
            <div className="max-h-52 space-y-1 overflow-auto">
              {own.map((c) => (
                <Checkbox key={c.id} label={c.name} checked={o.chart_ids.includes(c.id)} disabled={!o.chart_ids.includes(c.id) && o.chart_ids.length >= 10} onChange={(e) => set({ chart_ids: toggle(o.chart_ids, c.id, e.target.checked) })} />
              ))}
            </div>
          </fieldset>
        )}
        <div className="max-w-xl">
          <FilterEditor dataset={dataset} value={o.filters} onChange={(filters) => set({ filters })} />
        </div>
        <Button type="submit" look="primary" busy={form.busy}>
          Create report
        </Button>
      </form>
    </>
  );
}
