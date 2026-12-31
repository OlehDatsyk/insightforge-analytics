import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { api } from "~/api/client";
import type { AiSettings, Invitation, Member, Role, WorkspaceRef } from "~/api/types";
import { formatDate, formatDateTime } from "~/lib/format";
import { useTitle } from "~/lib/hooks";
import { useSession, useWorkspace } from "~/lib/session";
import { useSubmit } from "~/lib/useForm";
import { Button, Failure, IconButton, Loading, Note, PageHeader, Section } from "~/ui/basics";
import { Checkbox, Input, Select } from "~/ui/forms";
import { Confirm, Dialog, useNotify } from "~/ui/overlays";

const ROLES: Record<Role, string> = { viewer: "Viewer", analyst: "Analyst", admin: "Administrator", owner: "Owner" };
const ABOUT: Record<Role, string> = {
  viewer: "can look at everything and run analyses",
  analyst: "can upload data and create charts, dashboards and reports",
  admin: "can do everything except delete the workspace",
  owner: "can do everything, including deleting the workspace",
};

export function WorkspaceSettings() {
  const ws = useWorkspace();
  useTitle("Workspace");
  const { hash } = useLocation();
  useEffect(() => {
    if (hash) document.getElementById(hash.slice(1))?.scrollIntoView();
  }, [hash]);
  const [creating, setCreating] = useState(false);
  return (
    <>
      <PageHeader title="Workspace" actions={<Button onClick={() => setCreating(true)}>Create another workspace</Button>}>
        Your role here is {ROLES[ws.role].toLowerCase()}: you {ABOUT[ws.role]}.
      </PageHeader>
      <div className="max-w-3xl space-y-5">
        {ws.can("admin") && <Name />}
        <Members />
        {ws.can("admin") && <Invitations />}
        <Ai />
        {ws.can("admin") && <Audit />}
        <Leave />
      </div>
      {creating && <CreateWorkspace onClose={() => setCreating(false)} />}
    </>
  );
}

function CreateWorkspace({ onClose }: { onClose: () => void }) {
  const { refetch } = useSession();
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const form = useSubmit(async () => {
    const created = await api.post<WorkspaceRef>("/workspaces", { name });
    await refetch();
    onClose();
    navigate(`/w/${created.id}`);
  }, ["name"]);
  return (
    <Dialog title="Create workspace" onClose={onClose}>
      <form onSubmit={form.onSubmit} className="space-y-4">
        {form.error && <Note tone="bad">{form.error}</Note>}
        <p className="text-muted">Datasets, charts and members of different workspaces are completely separate.</p>
        <Input label="Name" required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} error={form.errorOf("name")} />
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" look="primary" busy={form.busy}>
            Create workspace
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Name() {
  const ws = useWorkspace();
  const { refetch } = useSession();
  const notify = useNotify();
  const [name, setName] = useState(ws.name);
  const form = useSubmit(async () => {
    await api.patch(ws.api(""), { name });
    await refetch();
    notify.done("The name was saved.");
  }, ["name"]);
  return (
    <Section title="Name">
      <form onSubmit={form.onSubmit} className="flex flex-wrap items-end gap-3">
        <div className="min-w-60 grow">
          <Input label="Name of the workspace" required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} error={form.errorOf("name") ?? form.error} />
        </div>
        <Button type="submit" busy={form.busy}>
          Save name
        </Button>
      </form>
    </Section>
  );
}

function Members() {
  const ws = useWorkspace();
  const { data: session } = useSession();
  const client = useQueryClient();
  const notify = useNotify();
  const [remove, setRemove] = useState<Member>();
  const list = useQuery({ queryKey: [ws.id, "members"], queryFn: ({ signal }) => api.get<Member[]>(ws.api("/members"), signal) });
  const refresh = () => client.invalidateQueries({ queryKey: [ws.id, "members"] });
  const change = useMutation({
    mutationFn: ({ id, role }: { id: string; role: Role }) => api.patch(ws.api(`/members/${id}`), { role }),
    onSuccess: () => notify.done("The role was changed."),
    onError: notify.failed,
    onSettled: refresh,
  });
  const admin = ws.can("admin");
  return (
    <Section title="Members">
      {list.isPending ? (
        <Loading />
      ) : list.isError ? (
        <Failure error={list.error} />
      ) : (
        <ul className="divide-y divide-line">
          {list.data.map((member) => {
            const me = member.user_id === session?.user?.id;
            const editable = admin && !me && (member.role !== "owner" || ws.role === "owner");
            return (
              <li key={member.user_id} className="flex flex-wrap items-center gap-3 py-2.5">
                <div className="min-w-48 grow">
                  <p className="font-medium">
                    {member.name} {me && <span className="font-normal text-muted">(you)</span>}
                  </p>
                  <p className="text-[0.9rem] text-muted">{member.email}</p>
                </div>
                {editable ? (
                  <>
                    <div className="w-40">
                      <Select
                        hideLabel
                        label={`Role of ${member.name}`}
                        value={member.role}
                        options={(Object.keys(ROLES) as Role[]).filter((role) => role !== "owner" || ws.role === "owner").map((role) => ({ value: role, label: ROLES[role] }))}
                        onChange={(e) => change.mutate({ id: member.user_id, role: e.target.value as Role })}
                      />
                    </div>
                    <IconButton label={`Remove ${member.name}`} icon={Trash2} onClick={() => setRemove(member)} />
                  </>
                ) : (
                  <span className="text-muted">{ROLES[member.role]}</span>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {remove && (
        <Confirm
          title="Remove member"
          action="Remove"
          onClose={() => setRemove(undefined)}
          onConfirm={async () => {
            await api.delete(ws.api(`/members/${remove.user_id}`));
            void refresh();
            notify.done(`${remove.name} was removed.`);
          }}
        >
          {remove.name} will lose access to this workspace immediately. Data they added stays.
        </Confirm>
      )}
    </Section>
  );
}

function Invitations() {
  const ws = useWorkspace();
  const client = useQueryClient();
  const notify = useNotify();
  const [role, setRole] = useState<Exclude<Role, "owner">>("analyst");
  const [link, setLink] = useState("");
  const key = [ws.id, "invitations"];
  const list = useQuery({ queryKey: key, queryFn: ({ signal }) => api.get<Invitation[]>(ws.api("/invitations"), signal) });
  const form = useSubmit(async () => {
    const created = await api.post<Invitation & { token: string }>(ws.api("/invitations"), { role });
    setLink(`${window.location.origin}/invite#${created.token}`);
    void client.invalidateQueries({ queryKey: key });
  });
  const revoke = useMutation({
    mutationFn: (id: string) => api.delete(ws.api(`/invitations/${id}`)),
    onError: notify.failed,
    onSettled: () => {
      setLink("");
      void client.invalidateQueries({ queryKey: key });
    },
  });
  return (
    <Section title="Invite people">
      <form onSubmit={form.onSubmit} className="space-y-4">
        <p className="max-w-[65ch] text-muted">Create a link and send it yourself. It works once and for seven days. The app does not send emails.</p>
        {form.error && <Note tone="bad">{form.error}</Note>}
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-60 grow">
            <Select label="Role" value={role} hint={`This person ${ABOUT[role]}.`} options={(["viewer", "analyst", "admin"] as const).map((r) => ({ value: r, label: ROLES[r] }))} onChange={(e) => setRole(e.target.value as typeof role)} />
          </div>
        </div>
        <Button type="submit" busy={form.busy}>
          Create invitation link
        </Button>
      </form>
      {link && (
        <div className="mt-4 flex items-end gap-2">
          <div className="grow">
            <Input label="Invitation link" readOnly value={link} hint="Copy it now. It is not shown again." onFocus={(e) => e.target.select()} />
          </div>
          <div className="pb-6.5">
            <Button
              icon={Copy}
              onClick={() =>
                navigator.clipboard.writeText(link).then(
                  () => notify.done("The link was copied."),
                  () => notify.failed(new Error("Copying is blocked by the browser. Select the link and copy it.")),
                )
              }
            >
              Copy
            </Button>
          </div>
        </div>
      )}
      {!!list.data?.length && (
        <div className="mt-5">
          <h3 className="mb-1">Open invitations</h3>
          <ul className="divide-y divide-line">
            {list.data.map((item) => (
              <li key={item.id} className="flex items-center justify-between gap-3 py-2">
                <span>
                  {ROLES[item.role]}, valid until {formatDate(item.expires_at)}
                </span>
                <Button small onClick={() => revoke.mutate(item.id)}>
                  Withdraw
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Section>
  );
}

const PROVIDERS = {
  anthropic: { name: "Anthropic (Claude)", model: "claude-opus-5-6" },
  openai: { name: "OpenAI", model: "" },
  gemini: { name: "Google Gemini", model: "" },
};
type Provider = keyof typeof PROVIDERS;

function Ai() {
  const ws = useWorkspace();
  const query = useQuery({ queryKey: [ws.id, "ai"], queryFn: ({ signal }) => api.get<AiSettings>(ws.api("/ai"), signal) });
  return (
    <Section title="AI provider" id="ai">
      {query.isPending ? (
        <Loading />
      ) : query.isError ? (
        <Failure error={query.error} />
      ) : ws.can("admin") ? (
        <AiForm key={JSON.stringify(query.data)} saved={query.data} />
      ) : (
        <p className="text-muted">
          {query.data.configured
            ? `Connected: ${PROVIDERS[query.data.provider as Provider].name}, model ${query.data.model}.`
            : "No provider is connected. The built-in analyst answers common questions without AI."}
        </p>
      )}
    </Section>
  );
}

function AiForm({ saved }: { saved: AiSettings }) {
  const ws = useWorkspace();
  const client = useQueryClient();
  const notify = useNotify();
  const [provider, setProvider] = useState<Provider>(saved.provider ?? "anthropic");
  const [model, setModel] = useState(saved.model ?? PROVIDERS.anthropic.model);
  const [key, setKey] = useState("");
  const [share, setShare] = useState(saved.share_results ?? true);
  const [disconnect, setDisconnect] = useState(false);
  const keepsKey = saved.configured && saved.provider === provider;
  const refresh = () => client.invalidateQueries({ queryKey: [ws.id, "ai"] });
  const form = useSubmit(async () => {
    await api.put(ws.api("/ai"), { provider, model, api_key: key || null, share_results: share });
    notify.done("The AI provider was saved.");
    await refresh();
  }, ["provider", "model", "api_key"]);
  const models = useMutation({
    mutationFn: () => api.post<{ models: string[] }>(ws.api("/ai/models"), { provider, api_key: key || null }),
  });
  return (
    <form onSubmit={form.onSubmit} className="space-y-4">
      <p className="max-w-[70ch] text-muted">
        Optional. A language model helps to understand freely worded questions and to write interpretations. It never calculates: every number comes from the engine. The provider bills your key for its use.
      </p>
      {form.error && <Note tone="bad">{form.error}</Note>}
      <div className="grid gap-4 sm:grid-cols-2">
        <Select
          label="Provider"
          value={provider}
          options={(Object.keys(PROVIDERS) as Provider[]).map((id) => ({ value: id, label: PROVIDERS[id].name }))}
          onChange={(e) => {
            const next = e.target.value as Provider;
            setProvider(next);
            setModel(next === saved.provider ? (saved.model ?? "") : PROVIDERS[next].model);
            models.reset();
          }}
        />
        <Input
          label="API key"
          type="password"
          autoComplete="off"
          required={!keepsKey}
          minLength={8}
          maxLength={400}
          value={key}
          placeholder={keepsKey ? `Saved: ${saved.key_hint}` : ""}
          error={form.errorOf("api_key")}
          hint="Stored encrypted and never shown again."
          onChange={(e) => setKey(e.target.value)}
        />
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-60 grow">
          <Input label="Model" required maxLength={100} list="ai-models" value={model} onChange={(e) => setModel(e.target.value)} error={form.errorOf("model")} />
          <datalist id="ai-models">
            {models.data?.models.map((id) => (
              <option key={id} value={id} />
            ))}
          </datalist>
        </div>
        <Button busy={models.isPending} disabled={!key && !keepsKey} onClick={() => models.mutate()}>
          Test key and list models
        </Button>
      </div>
      {models.isError && <Failure error={models.error} />}
      {models.data && <Note tone="good">The key works. {models.data.models.length} models are available; choose one in the model field.</Note>}
      <Checkbox
        label="Send results and category names to the provider"
        hint="Needed for interpretations and recommendations: calculated results, value ranges and the most frequent category values. Rows of your files are never sent. Without this, only the question, column names and column types are sent."
        checked={share}
        onChange={(e) => setShare(e.target.checked)}
      />
      <div className="flex flex-wrap gap-2">
        <Button type="submit" look="primary" busy={form.busy}>
          Save provider
        </Button>
        {saved.configured && <Button onClick={() => setDisconnect(true)}>Disconnect</Button>}
      </div>
      {disconnect && (
        <Confirm
          title="Disconnect the AI provider"
          action="Disconnect"
          onClose={() => setDisconnect(false)}
          onConfirm={async () => {
            await api.delete(ws.api("/ai"));
            await refresh();
          }}
        >
          The saved key will be deleted. The built-in analyst keeps answering common questions.
        </Confirm>
      )}
    </form>
  );
}

const ACTIONS: Record<string, string> = {
  "ai.configured": "saved the AI provider",
  "ai.removed": "disconnected the AI provider",
  "dashboard.created": "created the dashboard",
  "dashboard.deleted": "deleted the dashboard",
  "dataset.uploaded": "uploaded the dataset",
  "dataset.deleted": "deleted the dataset",
  "dataset.reprocessed": "changed the import settings of",
  "invitation.created": "created an invitation as",
  "invitation.revoked": "withdrew an invitation as",
  "member.joined": "joined as",
  "member.removed": "removed the member",
  "member.role_changed": "changed the role of",
  "report.created": "created the report",
  "report.deleted": "deleted the report",
  "workspace.created": "created the workspace",
  "workspace.renamed": "renamed the workspace to",
};
type Event = { id: string; action: string; target: string; user: string | null; created_at: string };

function Audit() {
  const ws = useWorkspace();
  const list = useQuery({ queryKey: [ws.id, "audit"], queryFn: ({ signal }) => api.get<Event[]>(ws.api("/audit"), signal) });
  return (
    <Section title="Activity">
      {list.isPending ? (
        <Loading />
      ) : list.isError ? (
        <Failure error={list.error} />
      ) : (
        <ul className="max-h-80 divide-y divide-line overflow-auto" tabIndex={0} aria-label="Activity">
          {list.data.map((event) => (
            <li key={event.id} className="flex flex-wrap justify-between gap-x-4 py-2 text-[0.93rem]">
              <span>
                {event.user ?? "A former member"} {ACTIONS[event.action] ?? event.action} {event.target}
              </span>
              <span className="text-muted">{formatDateTime(event.created_at)}</span>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

function Leave() {
  const ws = useWorkspace();
  const { data: session, refetch } = useSession();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const owner = ws.role === "owner";
  return (
    <Section title={owner ? "Delete workspace" : "Leave workspace"}>
      <p className="mb-4 text-muted">{owner ? "Deletes all datasets, charts, dashboards, reports and conversations of this workspace for everybody." : "You will lose access to everything in this workspace."}</p>
      <Button onClick={() => setOpen(true)}>{owner ? "Delete workspace…" : "Leave workspace…"}</Button>
      {open && (
        <Confirm
          title={owner ? "Delete workspace" : "Leave workspace"}
          action={owner ? "Delete workspace" : "Leave"}
          onClose={() => setOpen(false)}
          onConfirm={async () => {
            await api.delete(ws.api(owner ? "" : `/members/${session?.user?.id}`));
            navigate("/");
            await refetch();
          }}
        >
          {owner ? `“${ws.name}” and everything in it will be deleted. This cannot be undone.` : `You need a new invitation to come back to “${ws.name}”.`}
        </Confirm>
      )}
    </Section>
  );
}
