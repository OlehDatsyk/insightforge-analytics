import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileSpreadsheet, FlaskConical, Upload } from "lucide-react";
import { useRef, useState, type DragEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { api, messageOf, upload } from "~/api/client";
import type { Dataset, DatasetPage } from "~/api/types";
import { formatBytes, formatValue, plural, timeAgo } from "~/lib/format";
import { useSettled, useTitle } from "~/lib/hooks";
import { useSession, useWorkspace } from "~/lib/session";
import { Badge, Button, Empty, Failure, Loading, PageHeader, StatusBadge } from "~/ui/basics";
import { Input, Select } from "~/ui/forms";
import { Dialog, useNotify } from "~/ui/overlays";
import { Pager } from "~/ui/Pager";

const PAGE = 20;

export function Datasets() {
  const ws = useWorkspace();
  useTitle("Datasets");
  const [params, setParams] = useSearchParams();
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [sort, setSort] = useState("newest");
  const [page, setPage] = useState(1);
  const term = useSettled(search);
  const query = new URLSearchParams({ sort, page: String(page), page_size: String(PAGE), ...(term && { search: term }), ...(status && { status }) });
  const list = useQuery({
    queryKey: [ws.id, "datasets", query.toString()],
    queryFn: ({ signal }) => api.get<DatasetPage>(ws.api(`/datasets?${query}`), signal),
    placeholderData: keepPreviousData,
    refetchInterval: (q) => (q.state.data?.items.some((d) => d.status === "queued" || d.status === "processing") ? 1500 : false),
  });
  const canEdit = ws.can("analyst");
  const filtered = !!(term || status);
  const openUpload = (open: boolean) => setParams(open ? { upload: "1" } : {}, { replace: true });

  return (
    <>
      <PageHeader
        title="Datasets"
        actions={
          canEdit && (
            <Button look="primary" icon={Upload} onClick={() => openUpload(true)}>
              Upload a file
            </Button>
          )
        }
      >
        {list.data && list.data.used_bytes > 0 && `${formatBytes(list.data.used_bytes)} of ${formatBytes(list.data.limit_bytes)} used`}
      </PageHeader>
      {list.isPending ? (
        <Loading />
      ) : list.isError ? (
        <Failure error={list.error} retry={() => void list.refetch()} />
      ) : !list.data.total && !filtered ? (
        <Empty
          title="No datasets yet"
          action={
            canEdit && (
              <>
                <Button look="primary" icon={Upload} onClick={() => openUpload(true)}>
                  Upload a file
                </Button>
                <AddDemo />
              </>
            )
          }
        >
          {canEdit ? "Upload a CSV, XLSX or XLS file. The first row with column names is found automatically." : "An analyst or administrator can upload files to this workspace."}
        </Empty>
      ) : (
        <>
          <div className="mb-4 grid gap-3 sm:grid-cols-[1fr_12rem_12rem]">
            <Input
              hideLabel
              type="search"
              label="Search datasets"
              placeholder="Search by name or file"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
            />
            <Select
              hideLabel
              label="Status"
              value={status}
              placeholder="Every status"
              options={[
                { value: "ready", label: "Ready" },
                { value: "processing", label: "Processing" },
                { value: "queued", label: "Waiting" },
                { value: "failed", label: "Failed" },
              ]}
              onChange={(e) => {
                setStatus(e.target.value);
                setPage(1);
              }}
            />
            <Select
              hideLabel
              label="Order"
              value={sort}
              options={[
                { value: "newest", label: "Newest first" },
                { value: "rows", label: "Most rows first" },
                { value: "name", label: "By name" },
                { value: "size", label: "Largest file first" },
              ]}
              onChange={(e) => setSort(e.target.value)}
            />
          </div>
          {list.data.items.length ? <List items={list.data.items} /> : <p className="card p-6 text-muted">No dataset matches these filters.</p>}
          <Pager page={page} size={PAGE} total={list.data.total} onChange={setPage} />
          {canEdit && !list.data.items.some((d) => d.is_demo) && !filtered && (
            <div className="mt-5">
              <AddDemo />
            </div>
          )}
        </>
      )}
      {canEdit && params.has("upload") && <UploadDialog onClose={() => openUpload(false)} />}
    </>
  );
}

function List({ items }: { items: Dataset[] }) {
  const ws = useWorkspace();
  return (
    <ul className="card divide-y divide-line">
      {items.map((dataset) => (
        <li key={dataset.id}>
          <Link to={ws.to(`/datasets/${dataset.id}`)} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 hover:bg-canvas sm:px-5">
            <FileSpreadsheet size={20} aria-hidden className="shrink-0 text-muted" />
            <div className="min-w-48 grow basis-60">
              <p className="flex flex-wrap items-center gap-2 font-medium">
                {dataset.name}
                {dataset.is_demo && <Badge>Demo data</Badge>}
              </p>
              <p className="text-[0.88rem] text-muted">
                {dataset.status === "failed" ? dataset.error : `${dataset.original_filename}, ${formatBytes(dataset.size_bytes)}`}
              </p>
            </div>
            <p className="numbers text-[0.9rem] text-muted">
              {dataset.status === "ready" && `${plural(dataset.row_count ?? 0, "row")}, ${plural(dataset.column_count ?? 0, "column")}`}
            </p>
            <StatusBadge status={dataset.status} />
            <span className="w-24 text-right text-[0.88rem] text-muted">{timeAgo(dataset.created_at)}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

export function AddDemo() {
  const ws = useWorkspace();
  const client = useQueryClient();
  const navigate = useNavigate();
  const notify = useNotify();
  const add = useMutation({
    mutationFn: () => api.post<Dataset>(ws.api("/datasets/demo")),
    onSuccess: (dataset) => {
      void client.invalidateQueries({ queryKey: [ws.id] });
      navigate(ws.to(`/datasets/${dataset.id}`));
    },
    onError: notify.failed,
  });
  return (
    <Button icon={FlaskConical} busy={add.isPending} onClick={() => add.mutate()}>
      Add the demo dataset
    </Button>
  );
}

type Item = { file: File; share: number; state: "waiting" | "sending" | "done" | "failed"; error?: string; id?: string };

function UploadDialog({ onClose }: { onClose: () => void }) {
  const ws = useWorkspace();
  const client = useQueryClient();
  const navigate = useNavigate();
  const { data: session } = useSession();
  const limit = session?.server.max_upload_mb ?? 25;
  const [items, setItems] = useState<Item[]>([]);
  const [over, setOver] = useState(false);
  const [running, setRunning] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const stop = useRef<AbortController>(null);

  const send = async (files: File[]) => {
    if (!files.length || running) return;
    const queue: Item[] = files.map((file) => ({ file, share: 0, state: "waiting" }));
    setItems(queue);
    setRunning(true);
    const controller = new AbortController();
    stop.current = controller;
    const patch = (index: number, change: Partial<Item>) => setItems((all) => all.map((item, i) => (i === index ? { ...item, ...change } : item)));
    const uploaded: string[] = [];
    for (const [index, { file }] of queue.entries()) {
      if (controller.signal.aborted) break;
      if (!/\.(csv|xlsx|xls)$/i.test(file.name)) {
        patch(index, { state: "failed", error: "This file type is not supported. Use CSV, XLSX or XLS." });
        continue;
      }
      if (file.size > limit * 1024 * 1024) {
        patch(index, { state: "failed", error: `The file is larger than ${limit} MB.` });
        continue;
      }
      patch(index, { state: "sending" });
      try {
        const dataset = await upload<Dataset>(ws.api("/datasets/upload"), file, (share) => patch(index, { share }), controller.signal);
        uploaded.push(dataset.id);
        patch(index, { state: "done", share: 1, id: dataset.id });
      } catch (error) {
        patch(index, { state: "failed", error: controller.signal.aborted ? "Cancelled." : messageOf(error) });
      }
    }
    setRunning(false);
    void client.invalidateQueries({ queryKey: [ws.id] });
    if (queue.length === 1 && uploaded[0]) navigate(ws.to(`/datasets/${uploaded[0]}`));
  };
  const drop = (event: DragEvent) => {
    event.preventDefault();
    setOver(false);
    void send([...event.dataTransfer.files]);
  };
  const close = () => {
    stop.current?.abort();
    onClose();
  };
  return (
    <Dialog title="Upload files" onClose={close}>
      <div
        onDragOver={(event) => {
          event.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={drop}
        className={`rounded-xl border-2 border-dashed px-5 py-8 text-center ${over ? "border-brand bg-brand-soft" : "border-control"}`}
      >
        <input ref={input} type="file" multiple accept=".csv,.xlsx,.xls" className="sr-only" tabIndex={-1} aria-label="Choose files" onChange={(event) => void send([...(event.target.files ?? [])])} />
        <p className="mb-3">Drop CSV, XLSX or XLS files here</p>
        <Button look="primary" icon={Upload} disabled={running} onClick={() => input.current?.click()}>
          Choose files
        </Button>
        <p className="mt-3 text-[0.88rem] text-muted">
          Up to {limit} MB and {formatValue(session?.server.max_rows, "integer")} rows per file. Macros are never run.
        </p>
      </div>
      {!!items.length && (
        <ul className="mt-4 space-y-3" aria-live="polite">
          {items.map((item, index) => (
            <li key={index}>
              <div className="flex items-baseline justify-between gap-3">
                <span className="min-w-0 truncate font-medium">{item.file.name}</span>
                <span className="numbers shrink-0 text-[0.88rem] text-muted">
                  {item.state === "sending" ? `${Math.round(item.share * 100)}%` : { waiting: "Waiting", done: "Uploaded", failed: "Not uploaded" }[item.state]}
                </span>
              </div>
              {item.state === "failed" ? (
                <p className="text-[0.9rem] text-danger">{item.error}</p>
              ) : (
                <progress className="h-1.5 w-full accent-brand" value={item.share} max={1} aria-label={`Upload of ${item.file.name}`} />
              )}
            </li>
          ))}
        </ul>
      )}
      <div className="mt-5 flex justify-end gap-2">
        {running && <Button onClick={() => stop.current?.abort()}>Cancel upload</Button>}
        {!running && !!items.length && <Button onClick={close}>Close</Button>}
      </div>
    </Dialog>
  );
}
