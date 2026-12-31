import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, ChartColumn, Download, FileText, MessageSquareText, Pencil, Telescope, Trash2 } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router";
import { api, download } from "~/api/client";
import type { Column, DatasetDetail, DatasetOptions, Filter, Preview } from "~/api/types";
import { formatBytes, formatCell, formatDateTime, formatValue, plural } from "~/lib/format";
import { useSettled, useTitle } from "~/lib/hooks";
import { useWorkspace } from "~/lib/session";
import { useSubmit } from "~/lib/useForm";
import { isDate, isNumber } from "~/spec/labels";
import { FilterEditor, usable, useDataset } from "~/spec/pickers";
import { Badge, Button, Failure, LinkButton, Loading, Note, PageHeader, StatusBadge } from "~/ui/basics";
import { Input, Select, TextArea } from "~/ui/forms";
import { Confirm, Dialog, useNotify } from "~/ui/overlays";
import { Pager } from "~/ui/Pager";
import { Tabs } from "~/ui/Tabs";

const TYPES: Record<string, string> = { integer: "Whole number", decimal: "Decimal number", boolean: "Yes or no", date: "Date", datetime: "Date and time", text: "Text" };

export function DatasetView() {
  const { datasetId = "" } = useParams();
  const ws = useWorkspace();
  const notify = useNotify();
  const client = useQueryClient();
  const navigate = useNavigate();
  const [tab, setTab] = useState("rows");
  const [dialog, setDialog] = useState<"edit" | "delete">();
  const query = useDataset(datasetId);
  const dataset = query.data;
  useTitle(dataset?.name);
  if (query.isPending) return <Loading />;
  if (query.isError || !dataset) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const ready = dataset.status === "ready";
  const canEdit = ws.can("analyst");
  const save = (path: string) => download(ws.api(`/datasets/${dataset.id}${path}`)).catch(notify.failed);

  return (
    <>
      <PageHeader
        title={dataset.name}
        badge={
          <>
            {dataset.is_demo && <Badge>Demo data</Badge>}
            {!ready && <StatusBadge status={dataset.status} />}
          </>
        }
        actions={
          <>
            {ready && (
              <>
                <LinkButton look="primary" icon={Telescope} to={ws.to(`/explore?dataset=${dataset.id}`)}>
                  Analyse
                </LinkButton>
                {canEdit && (
                  <LinkButton icon={ChartColumn} to={ws.to(`/charts/new?dataset=${dataset.id}`)}>
                    Create chart
                  </LinkButton>
                )}
                <LinkButton icon={MessageSquareText} to={ws.to(`/assistant?dataset=${dataset.id}`)}>
                  Ask
                </LinkButton>
                {canEdit && (
                  <LinkButton icon={FileText} to={ws.to(`/reports/new?dataset=${dataset.id}`)}>
                    Create report
                  </LinkButton>
                )}
              </>
            )}
            {canEdit && (
              <>
                <Button icon={Pencil} onClick={() => setDialog("edit")}>
                  Edit
                </Button>
                <Button icon={Trash2} onClick={() => setDialog("delete")}>
                  Delete
                </Button>
              </>
            )}
          </>
        }
      >
        {dataset.description && <p>{dataset.description}</p>}
        <p>
          {dataset.original_filename}, {formatBytes(dataset.size_bytes)}, uploaded {formatDateTime(dataset.created_at)}
        </p>
      </PageHeader>

      {(dataset.status === "queued" || dataset.status === "processing") && (
        <div className="card p-6" role="status">
          <p className="font-medium">{dataset.status === "queued" ? "The file is waiting to be processed." : "The file is being checked and read."}</p>
          <p className="mt-1 mb-4 text-muted">This page updates by itself. You can leave it and come back later.</p>
          <progress className="w-full accent-brand" aria-label="Processing" />
        </div>
      )}
      {dataset.status === "failed" && (
        <div className="space-y-5">
          <Note tone="bad">{dataset.error}</Note>
          {canEdit && <ImportOptions key={dataset.processed_at} dataset={dataset} />}
        </div>
      )}
      {ready && (
        <div className="space-y-5">
          <dl className="card numbers grid grid-cols-2 sm:grid-cols-4 sm:divide-x sm:divide-line">
            <Fact name="Rows" value={formatValue(dataset.row_count, "integer")} />
            <Fact name="Columns" value={formatValue(dataset.column_count, "integer")} />
            <Fact name="Missing cells" value={formatValue(dataset.missing_cells, "integer")} />
            <Fact name="Duplicate rows" value={formatValue(dataset.duplicate_rows, "integer")} />
          </dl>
          {!!dataset.warnings.length && (
            <Note tone="warn">
              <ul className="space-y-1">
                {dataset.warnings.map((warning) => (
                  <li key={warning}>{warning}</li>
                ))}
              </ul>
            </Note>
          )}
          <Tabs
            label="Dataset"
            value={tab}
            onChange={setTab}
            tabs={[
              { id: "rows", name: "Rows", content: <Rows key={dataset.processed_at} dataset={dataset} /> },
              { id: "columns", name: "Columns", content: <Columns dataset={dataset} /> },
              ...(canEdit ? [{ id: "import", name: "Import settings", content: <ImportOptions key={dataset.processed_at} dataset={dataset} /> }] : []),
            ]}
          />
          <div className="flex flex-wrap gap-2">
            <Button small icon={Download} onClick={() => void save("/file")}>
              Original file
            </Button>
            <Button small icon={Download} onClick={() => void save("/export.csv")}>
              Cleaned data as CSV
            </Button>
          </div>
        </div>
      )}
      {dialog === "edit" && <EditDialog dataset={dataset} onClose={() => setDialog(undefined)} />}
      {dialog === "delete" && (
        <Confirm
          title="Delete dataset"
          action="Delete dataset"
          onClose={() => setDialog(undefined)}
          onConfirm={async () => {
            await api.delete(ws.api(`/datasets/${dataset.id}`));
            navigate(ws.to("/datasets"));
            client.removeQueries({ queryKey: [ws.id, "dataset", dataset.id] });
            void client.invalidateQueries({ queryKey: [ws.id] });
            notify.done("The dataset was deleted.");
          }}
        >
          <p>
            “{dataset.name}” and its file will be deleted for everybody in this workspace
            {dataset.chart_count > 0 && `, together with ${plural(dataset.chart_count, "chart")} made from it`}. Finished reports stay. This cannot be undone.
          </p>
        </Confirm>
      )}
    </>
  );
}

function Fact({ name, value }: { name: string; value: string }) {
  return (
    <div className="p-4">
      <dt className="text-muted">{name}</dt>
      <dd className="text-xl font-semibold">{value}</dd>
    </div>
  );
}

function Rows({ dataset }: { dataset: DatasetDetail }) {
  const ws = useWorkspace();
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState<{ column: string; descending: boolean }>();
  const [filters, setFilters] = useState<Filter[]>([]);
  const [showFilters, setShowFilters] = useState(false);
  const active = useSettled(usable(filters));
  const body = { page, page_size: 50, sort: sort?.column ?? null, descending: sort?.descending ?? false, filters: active };
  const rows = useQuery({
    queryKey: [ws.id, "rows", dataset.id, dataset.processed_at, body],
    queryFn: ({ signal }) => api.post<Preview>(ws.api(`/datasets/${dataset.id}/rows`), body, signal),
    placeholderData: keepPreviousData,
  });
  const change = (next: Filter[]) => {
    setFilters(next);
    setPage(1);
  };
  return (
    <div className="card p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <p className="numbers text-muted" aria-live="polite">
          {rows.data && (active.length ? `${plural(rows.data.total, "row")} match the filters` : plural(rows.data.total, "row"))}
        </p>
        <Button small aria-expanded={showFilters} onClick={() => setShowFilters(!showFilters)}>
          Filters{filters.length ? ` (${filters.length})` : ""}
        </Button>
      </div>
      {showFilters && (
        <div className="mb-4 max-w-xl">
          <FilterEditor dataset={dataset} value={filters} onChange={change} />
        </div>
      )}
      {rows.isPending ? (
        <Loading />
      ) : rows.isError ? (
        <Failure error={rows.error} retry={() => void rows.refetch()} />
      ) : (
        <>
          <div className={`max-h-[34rem] overflow-auto rounded-lg border border-line ${rows.isPlaceholderData ? "opacity-60" : ""}`} tabIndex={0} role="region" aria-label="Rows of the dataset">
            <table className="numbers w-full text-[0.88rem]">
              <thead className="sticky top-0 bg-canvas">
                <tr>
                  {dataset.columns.map((column) => {
                    const sorted = sort?.column === column.name;
                    const Arrow = sort?.descending ? ArrowDown : ArrowUp;
                    return (
                      <th key={column.name} scope="col" aria-sort={sorted ? (sort.descending ? "descending" : "ascending") : undefined} className="border-b border-line p-0 text-left font-medium">
                        <button
                          type="button"
                          className={`flex w-full items-center gap-1 px-3 py-2 whitespace-nowrap hover:bg-brand-soft ${isNumber(column) ? "justify-end" : ""}`}
                          onClick={() => {
                            setPage(1);
                            setSort(!sorted ? { column: column.name, descending: false } : sort.descending ? undefined : { column: column.name, descending: true });
                          }}
                        >
                          {column.name}
                          {sorted && <Arrow size={14} aria-hidden />}
                        </button>
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody>
                {rows.data.rows.map((row, index) => (
                  <tr key={index} className="border-b border-line last:border-0">
                    {row.map((cell, i) => (
                      <td key={i} className={`max-w-72 truncate px-3 py-1.5 whitespace-nowrap ${dataset.columns[i] && isNumber(dataset.columns[i]) ? "text-right" : ""}`} title={String(cell ?? "")}>
                        {cell === null ? <span className="text-muted">empty</span> : typeof cell === "boolean" ? (cell ? "Yes" : "No") : dataset.columns[i]?.role === "identifier" ? String(cell) : formatCell(cell)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
            {!rows.data.rows.length && <p className="p-4 text-muted">No row matches the filters.</p>}
          </div>
          <Pager page={page} size={50} total={rows.data.total} onChange={setPage} />
        </>
      )}
    </div>
  );
}

type Profile = { mean?: number; median?: number; min?: number | string; max?: number | string; sum?: number; histogram?: { count: number }[]; top?: { value: string | boolean; count: number }[] };

function Columns({ dataset }: { dataset: DatasetDetail }) {
  return (
    <ul className="card divide-y divide-line">
      {dataset.columns.map((column) => (
        <li key={column.name} className="grid gap-x-6 gap-y-2 p-4 md:grid-cols-[minmax(12rem,1fr)_minmax(12rem,1fr)_minmax(16rem,1.5fr)]">
          <div>
            <p className="font-medium">{column.name}</p>
            <p className="text-muted">{TYPES[column.dtype]}</p>
          </div>
          <div className="numbers text-[0.9rem]">
            <p>{plural(column.distinct, "different value")}</p>
            <p className={column.missing ? "text-warn" : "text-muted"}>{column.missing ? `${formatValue(column.missing, "integer")} missing (${formatValue((column.missing / (dataset.row_count || 1)) * 100, "percent")})` : "Nothing missing"}</p>
            {column.invalid > 0 && <p className="text-warn">{plural(column.invalid, "value")} could not be read</p>}
          </div>
          <Summary column={column} rows={dataset.row_count ?? 0} />
        </li>
      ))}
    </ul>
  );
}

function Summary({ column, rows }: { column: Column; rows: number }) {
  const profile = column.profile as Profile;
  const isId = column.role === "identifier";
  const show = (value: number | string | undefined) => (isId ? String(value) : formatCell(value));
  if (isNumber(column) && profile.histogram) {
    const highest = Math.max(...profile.histogram.map((bin) => bin.count), 1);
    return (
      <div className="numbers flex items-end gap-5 text-[0.9rem]">
        <div>
          <p>
            {show(profile.min)} to {show(profile.max)}
          </p>
          {!isId && (
            <p className="text-muted">
              Average {formatValue(profile.mean)}, median {formatValue(profile.median)}
            </p>
          )}
        </div>
        {!isId && <svg viewBox={`0 0 ${profile.histogram.length * 6} 32`} className="ml-auto h-9 w-32 shrink-0" role="img" aria-label={`Distribution of ${column.name}`}>
          {profile.histogram.map((bin, index) => {
            const height = bin.count ? Math.max(1.5, (bin.count / highest) * 32) : 0;
            return <rect key={index} x={index * 6} y={32 - height} width={5} height={height} fill="#257de0" />;
          })}
        </svg>}
      </div>
    );
  }
  if (isDate(column))
    return (
      <p className="numbers text-[0.9rem]">
        {profile.min ?? "–"} to {profile.max ?? "–"}
      </p>
    );
  return (
    <ul className="numbers flex flex-wrap gap-x-4 gap-y-1 text-[0.9rem]">
      {profile.top?.slice(0, 4).map((entry) => (
        <li key={String(entry.value)}>
          {typeof entry.value === "boolean" ? (entry.value ? "Yes" : "No") : entry.value} <span className="text-muted">{formatValue((entry.count / (rows || 1)) * 100, "percent")}</span>
        </li>
      ))}
    </ul>
  );
}

const ENCODINGS = [
  { value: "utf-8", label: "Unicode (UTF-8)" },
  { value: "cp1252", label: "Western European (Windows-1252)" },
  { value: "cp1250", label: "Central European (Windows-1250)" },
  { value: "cp1251", label: "Cyrillic (Windows-1251)" },
  { value: "koi8-r", label: "Cyrillic (KOI8-R)" },
];

/** How the file is read. Saving reads the original file again. */
function ImportOptions({ dataset }: { dataset: DatasetDetail }) {
  const ws = useWorkspace();
  const client = useQueryClient();
  const notify = useNotify();
  const saved = dataset.options as Partial<DatasetOptions>;
  const sheets = (dataset.source_info.sheets ?? []) as string[];
  const [sheet, setSheet] = useState(saved.sheet ?? (dataset.source_info.sheet as string | undefined) ?? "");
  const [encoding, setEncoding] = useState<string>(saved.encoding ?? "");
  const [types, setTypes] = useState<NonNullable<DatasetOptions["columns"]>>(saved.columns ?? {});
  const save = useMutation({
    mutationFn: () =>
      api.put(ws.api(`/datasets/${dataset.id}/options`), {
        sheet: sheets.length > 1 && sheet ? sheet : null,
        encoding: (encoding || null) as DatasetOptions["encoding"],
        // Another sheet has other columns, so the chosen types no longer fit.
        columns: sheet === ((saved.sheet ?? dataset.source_info.sheet) || "") ? types : {},
      } satisfies DatasetOptions),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: [ws.id] });
      notify.done("The file is read again with these settings.");
    },
    onError: notify.failed,
  });
  return (
    <div className="card space-y-5 p-4 sm:p-5">
      <p className="max-w-[70ch] text-muted">Types, dates and characters are detected automatically. Change them here if something was read wrongly. The original file is never changed.</p>
      <div className="grid max-w-2xl gap-4 sm:grid-cols-2">
        {sheets.length > 1 && <Select label="Sheet" value={sheet} options={sheets.map((name) => ({ value: name, label: name }))} onChange={(e) => setSheet(e.target.value)} />}
        {dataset.file_kind === "csv" && (
          <Select label="Character set" value={encoding} placeholder={`Automatic${dataset.source_info.encoding ? ` (${String(dataset.source_info.encoding)})` : ""}`} options={ENCODINGS} onChange={(e) => setEncoding(e.target.value)} />
        )}
      </div>
      {!!dataset.columns.length && (
        <div className="max-w-2xl space-y-2">
          <h3>Column types</h3>
          {dataset.columns.map((column) => {
            const chosen = types[column.name];
            const set = (next: typeof chosen) => {
              const rest = Object.fromEntries(Object.entries(types).filter(([name]) => name !== column.name));
              setTypes(next ? { ...rest, [column.name]: next } : rest);
            };
            return (
              <div key={column.name} className="grid items-center gap-2 sm:grid-cols-[1fr_13rem_13rem]">
                <span>{column.name}</span>
                <Select
                  hideLabel
                  label={`Type of ${column.name}`}
                  value={chosen?.type ?? ""}
                  placeholder={chosen ? "Automatic" : `Automatic (${TYPES[column.dtype]?.toLowerCase()})`}
                  options={Object.entries(TYPES).map(([value, label]) => ({ value, label }))}
                  onChange={(e) => set(e.target.value ? { type: e.target.value as NonNullable<typeof chosen>["type"] } : undefined)}
                />
                {(chosen?.type === "date" || chosen?.type === "datetime") && (
                  <Select
                    hideLabel
                    label={`Date format of ${column.name}`}
                    value={chosen.date_order ?? ""}
                    placeholder="Detect the order"
                    options={[
                      { value: "dmy", label: "Day first (31/12/2025)" },
                      { value: "mdy", label: "Month first (12/31/2025)" },
                    ]}
                    onChange={(e) => set({ ...chosen, date_order: (e.target.value || null) as "dmy" | "mdy" | null })}
                  />
                )}
              </div>
            );
          })}
        </div>
      )}
      <Button look="primary" busy={save.isPending} onClick={() => save.mutate()}>
        Save and read again
      </Button>
    </div>
  );
}

function EditDialog({ dataset, onClose }: { dataset: DatasetDetail; onClose: () => void }) {
  const ws = useWorkspace();
  const client = useQueryClient();
  const [name, setName] = useState(dataset.name);
  const [description, setDescription] = useState(dataset.description);
  const form = useSubmit(async () => {
    await api.patch(ws.api(`/datasets/${dataset.id}`), { name, description });
    await client.invalidateQueries({ queryKey: [ws.id] });
    onClose();
  }, ["name", "description"]);
  return (
    <Dialog title="Edit dataset" onClose={onClose}>
      <form onSubmit={form.onSubmit} className="space-y-4">
        {form.error && <Note tone="bad">{form.error}</Note>}
        <Input label="Name" required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} error={form.errorOf("name")} />
        <TextArea label="Description" maxLength={2000} value={description} onChange={(e) => setDescription(e.target.value)} error={form.errorOf("description")} hint="Where the data comes from and what one row means. Reports show this text." />
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" look="primary" busy={form.busy}>
            Save
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

