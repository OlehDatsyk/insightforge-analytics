import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";
import { api } from "~/api/client";
import type { Session } from "~/api/types";
import { formatDateTime } from "~/lib/format";
import { useTitle } from "~/lib/hooks";
import { useSession, useSetSession } from "~/lib/session";
import { useSubmit } from "~/lib/useForm";
import { Badge, Button, Failure, Loading, Note, PageHeader, Section } from "~/ui/basics";
import { Input } from "~/ui/forms";
import { Dialog, useNotify } from "~/ui/overlays";

type Login = { device: string; created_at: string; last_seen_at: string; current: boolean };

export function AccountSettings() {
  useTitle("Account");
  return (
    <>
      <PageHeader title="Account" />
      <div className="max-w-2xl space-y-5">
        <Profile />
        <Password />
        <Sessions />
        <DeleteAccount />
      </div>
    </>
  );
}

function Profile() {
  const { data } = useSession();
  const client = useQueryClient();
  const notify = useNotify();
  const [name, setName] = useState(data?.user?.name ?? "");
  const form = useSubmit(async () => {
    await api.patch("/account", { name });
    await client.invalidateQueries({ queryKey: ["session"] });
    notify.done("Your name was saved.");
  }, ["name"]);
  return (
    <Section title="Profile">
      <form onSubmit={form.onSubmit} className="space-y-4">
        {form.error && <Note tone="bad">{form.error}</Note>}
        <Input label="Name" autoComplete="name" required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} error={form.errorOf("name")} />
        <p className="text-muted">Email: {data?.user?.email}</p>
        <Button type="submit" busy={form.busy}>
          Save name
        </Button>
      </form>
    </Section>
  );
}

function Password() {
  const client = useQueryClient();
  const notify = useNotify();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const form = useSubmit(async () => {
    await api.post("/account/password", { current_password: current, new_password: next });
    setCurrent("");
    setNext("");
    void client.invalidateQueries({ queryKey: ["logins"] });
    notify.done("The password was changed. All other devices were signed out.");
  }, ["current_password", "new_password"]);
  return (
    <Section title="Password">
      <form onSubmit={form.onSubmit} className="space-y-4">
        {form.error && <Note tone="bad">{form.error}</Note>}
        <Input label="Current password" type="password" autoComplete="current-password" required value={current} onChange={(e) => setCurrent(e.target.value)} error={form.errorOf("current_password")} />
        <Input label="New password" type="password" autoComplete="new-password" required minLength={10} maxLength={200} value={next} onChange={(e) => setNext(e.target.value)} error={form.errorOf("new_password")} hint="At least 10 characters." />
        <Button type="submit" busy={form.busy}>
          Change password
        </Button>
      </form>
    </Section>
  );
}

function Sessions() {
  const client = useQueryClient();
  const notify = useNotify();
  const list = useQuery({ queryKey: ["logins"], queryFn: ({ signal }) => api.get<Login[]>("/account/sessions", signal) });
  const form = useSubmit(async () => {
    await api.delete("/account/sessions");
    await client.invalidateQueries({ queryKey: ["logins"] });
    notify.done("All other devices were signed out.");
  });
  return (
    <Section title="Signed-in devices">
      {list.isPending ? (
        <Loading />
      ) : list.isError ? (
        <Failure error={list.error} />
      ) : (
        <form onSubmit={form.onSubmit} className="space-y-4">
          {form.error && <Note tone="bad">{form.error}</Note>}
          <ul className="divide-y divide-line">
            {list.data.map((login, index) => (
              <li key={index} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <span>{login.device}</span>
                {login.current ? <Badge tone="good">This device</Badge> : <span className="text-[0.9rem] text-muted">Last used {formatDateTime(login.last_seen_at)}</span>}
              </li>
            ))}
          </ul>
          {list.data.length > 1 && (
            <Button type="submit" busy={form.busy}>
              Sign out all other devices
            </Button>
          )}
        </form>
      )}
    </Section>
  );
}

function DeleteAccount() {
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState("");
  const setSession = useSetSession();
  const navigate = useNavigate();
  const form = useSubmit(async () => {
    await api.post("/account/delete", { password });
    const session = await api.get<Session>("/session");
    navigate("/");
    setSession(session);
  }, ["password"]);
  return (
    <Section title="Delete account">
      <p className="mb-4 max-w-[65ch] text-muted">Deletes your account and every workspace in which you are the only member, with all datasets, charts, dashboards and reports in it.</p>
      <Button onClick={() => setOpen(true)}>Delete account…</Button>
      {open && (
        <Dialog title="Delete account" onClose={() => setOpen(false)}>
          <form onSubmit={form.onSubmit} className="space-y-4">
            {form.error && <Note tone="bad">{form.error}</Note>}
            <p>This cannot be undone. Enter your password to confirm.</p>
            <Input label="Password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} error={form.errorOf("password")} />
            <div className="flex justify-end gap-2">
              <Button onClick={() => setOpen(false)}>Cancel</Button>
              <Button type="submit" look="danger" busy={form.busy}>
                Delete account
              </Button>
            </div>
          </form>
        </Dialog>
      )}
    </Section>
  );
}
