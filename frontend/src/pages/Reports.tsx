import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { api } from "~/api/client";
import type { ReportRef } from "~/api/types";
import { formatDateTime } from "~/lib/format";
import { useTitle } from "~/lib/hooks";
import { useWorkspace } from "~/lib/session";
import { Empty, Failure, LinkButton, Loading, PageHeader, StatusBadge } from "~/ui/basics";
import { Input } from "~/ui/forms";

export function Reports() {
  const ws = useWorkspace();
  useTitle("Reports");
  const [search, setSearch] = useState("");
  const list = useQuery({
    queryKey: [ws.id, "reports"],
    queryFn: ({ signal }) => api.get<ReportRef[]>(ws.api("/reports"), signal),
    refetchInterval: (q) => (q.state.data?.some((r) => r.status === "queued" || r.status === "processing") ? 1500 : false),
  });
  const create = ws.can("analyst") && (
    <LinkButton look="primary" icon={Plus} to={ws.to("/reports/new")}>
      Create report
    </LinkButton>
  );
  if (list.isPending) return <Loading />;
  if (list.isError) return <Failure error={list.error} retry={() => void list.refetch()} />;
  const found = list.data.filter((r) => r.name.toLowerCase().includes(search.trim().toLowerCase()));
  return (
    <>
      <PageHeader title="Reports" actions={create} />
      {!list.data.length ? (
        <Empty title="No reports yet" action={create}>
          A report keeps the numbers as they were on the day it was made: a summary, key figures, charts, trends, unusual periods and limits. You can download it as PDF or CSV.
        </Empty>
      ) : (
        <>
          <div className="mb-4 max-w-md">
            <Input hideLabel type="search" label="Search reports" placeholder="Search by name" value={search} onChange={(e) => setSearch(e.target.value)} />
          </div>
          {!found.length && <p className="card p-6 text-muted">No report matches the search.</p>}
          {!!found.length && (
            <ul className="card divide-y divide-line">
              {found.map((report) => (
                <li key={report.id}>
                  <Link to={ws.to(`/reports/${report.id}`)} className="flex flex-wrap items-center gap-x-5 gap-y-1 px-5 py-3.5 hover:bg-canvas">
                    <span className="min-w-48 grow basis-60">
                      <span className="font-medium">{report.name}</span>
                      {report.error && <span className="block text-[0.9rem] text-danger">{report.error}</span>}
                    </span>
                    <StatusBadge status={report.status} />
                    <span className="text-[0.9rem] text-muted">{formatDateTime(report.created_at)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </>
  );
}
