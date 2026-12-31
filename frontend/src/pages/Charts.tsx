import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { api } from "~/api/client";
import type { Chart, ChartData } from "~/api/types";
import { ChartView } from "~/charts/ChartView";
import { plural, timeAgo } from "~/lib/format";
import { useTitle } from "~/lib/hooks";
import { useWorkspace } from "~/lib/session";
import { CHARTS } from "~/spec/labels";
import { Empty, Failure, LinkButton, Loading, PageHeader } from "~/ui/basics";
import { Input } from "~/ui/forms";
import { Pager } from "~/ui/Pager";

const PAGE = 12;

export function useCharts() {
  const ws = useWorkspace();
  return useQuery({ queryKey: [ws.id, "charts"], queryFn: ({ signal }) => api.get<Chart[]>(ws.api("/charts"), signal) });
}

export function Charts() {
  const ws = useWorkspace();
  useTitle("Charts");
  const charts = useCharts();
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const canEdit = ws.can("analyst");
  const create = canEdit && (
    <LinkButton look="primary" icon={Plus} to={ws.to("/charts/new")}>
      Create chart
    </LinkButton>
  );
  if (charts.isPending) return <Loading />;
  if (charts.isError) return <Failure error={charts.error} retry={() => void charts.refetch()} />;
  const term = search.trim().toLowerCase();
  const found = charts.data.filter((c) => `${c.name} ${c.dataset_name}`.toLowerCase().includes(term));
  return (
    <>
      <PageHeader title="Charts" actions={create} />
      {!charts.data.length ? (
        <Empty title="No saved charts yet" action={create}>
          A saved chart always shows the current data of its dataset. You can place it on any number of dashboards and in reports.
        </Empty>
      ) : (
        <>
          <div className="mb-4 max-w-md">
            <Input
              hideLabel
              type="search"
              label="Search charts"
              placeholder="Search by chart or dataset"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
            />
          </div>
          {!found.length && <p className="card p-6 text-muted">No chart matches the search.</p>}
          <ul className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {found.slice((page - 1) * PAGE, page * PAGE).map((chart) => (
              <li key={chart.id} className="card relative p-4 hover:border-control">
                <h2 className="text-base">
                  <Link to={ws.to(`/charts/${chart.id}`)} className="after:absolute after:inset-0">
                    {chart.name}
                  </Link>
                </h2>
                <p className="mb-3 text-[0.88rem] text-muted">
                  {CHARTS[chart.spec.type]} from {chart.dataset_name}
                </p>
                <Thumbnail chart={chart} />
                <p className="mt-3 text-[0.88rem] text-muted">
                  {chart.dashboards ? `On ${plural(chart.dashboards, "dashboard")}` : "Not on a dashboard"}, changed {timeAgo(chart.updated_at)}
                </p>
              </li>
            ))}
          </ul>
          <Pager page={page} size={PAGE} total={found.length} onChange={setPage} />
        </>
      )}
    </>
  );
}

function Thumbnail({ chart }: { chart: Chart }) {
  const ws = useWorkspace();
  const data = useQuery({
    queryKey: [ws.id, "chart-data", chart.dataset_id, chart.updated_at, chart.spec],
    queryFn: ({ signal }) => api.post<ChartData>(ws.api(`/datasets/${chart.dataset_id}/chart-data`), chart.spec, signal),
  });
  return (
    <div className="pointer-events-none h-52 overflow-hidden" inert>
      {data.data ? <ChartView data={data.data} name={chart.name} /> : data.isError ? <Failure error={data.error} /> : <Loading />}
    </div>
  );
}
