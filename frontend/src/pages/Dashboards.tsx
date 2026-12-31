import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api } from "~/api/client";
import type { Dashboard, DashboardRef } from "~/api/types";
import { plural, timeAgo } from "~/lib/format";
import { useTitle } from "~/lib/hooks";
import { useWorkspace } from "~/lib/session";
import { useSubmit } from "~/lib/useForm";
import { Button, Empty, Failure, Loading, Note, PageHeader } from "~/ui/basics";
import { Input, TextArea } from "~/ui/forms";
import { Dialog } from "~/ui/overlays";

export function Dashboards() {
  const ws = useWorkspace();
  useTitle("Dashboards");
  const [creating, setCreating] = useState(false);
  const list = useQuery({ queryKey: [ws.id, "dashboards"], queryFn: ({ signal }) => api.get<DashboardRef[]>(ws.api("/dashboards"), signal) });
  const create = ws.can("analyst") && (
    <Button look="primary" icon={Plus} onClick={() => setCreating(true)}>
      Create dashboard
    </Button>
  );
  if (list.isPending) return <Loading />;
  if (list.isError) return <Failure error={list.error} retry={() => void list.refetch()} />;
  return (
    <>
      <PageHeader title="Dashboards" actions={create} />
      {!list.data.length ? (
        <Empty title="No dashboards yet" action={create}>
          A dashboard shows several saved charts together and filters all of them at once.
        </Empty>
      ) : (
        <ul className="card divide-y divide-line">
          {list.data.map((dashboard) => (
            <li key={dashboard.id}>
              <Link to={ws.to(`/dashboards/${dashboard.id}`)} className="flex flex-wrap items-baseline gap-x-5 gap-y-1 px-5 py-3.5 hover:bg-canvas">
                <span className="min-w-48 grow basis-60">
                  <span className="font-medium">{dashboard.name}</span>
                  {dashboard.description && <span className="block text-[0.9rem] text-muted">{dashboard.description}</span>}
                </span>
                <span className="text-[0.9rem] text-muted">{plural(dashboard.widget_count, "chart")}</span>
                <span className="w-32 text-right text-[0.9rem] text-muted">{timeAgo(dashboard.updated_at)}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
      {creating && <CreateDialog onClose={() => setCreating(false)} />}
    </>
  );
}

function CreateDialog({ onClose }: { onClose: () => void }) {
  const ws = useWorkspace();
  const client = useQueryClient();
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const form = useSubmit(async () => {
    const dashboard = await api.post<Dashboard>(ws.api("/dashboards"), { name, description });
    void client.invalidateQueries({ queryKey: [ws.id] });
    navigate(ws.to(`/dashboards/${dashboard.id}?edit=1`));
  }, ["name", "description"]);
  return (
    <Dialog title="Create dashboard" onClose={onClose}>
      <form onSubmit={form.onSubmit} className="space-y-4">
        {form.error && <Note tone="bad">{form.error}</Note>}
        <Input label="Name" required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} error={form.errorOf("name")} />
        <TextArea label="Description" maxLength={2000} value={description} onChange={(e) => setDescription(e.target.value)} error={form.errorOf("description")} />
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" look="primary" busy={form.busy}>
            Create
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
