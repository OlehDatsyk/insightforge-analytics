import { useQuery } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Link, Navigate, useLocation, useNavigate, useSearchParams } from "react-router";
import { api } from "~/api/client";
import type { Role, Session } from "~/api/types";
import { useTitle } from "~/lib/hooks";
import { useSession, useSetSession } from "~/lib/session";
import { useSubmit } from "~/lib/useForm";
import { Button, Failure, LinkButton, Loading, Note } from "~/ui/basics";
import { Input } from "~/ui/forms";
import { Logo } from "~/ui/Logo";

function Frame({ title, children }: { title: string; children: ReactNode }) {
  useTitle(title);
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-md flex-col justify-center px-4 py-10">
      <Link to="/" className="mb-6 self-start rounded-lg" aria-label="InsightForge AI, start page">
        <Logo />
      </Link>
      <div className="card p-6">
        <h1 className="mb-5 text-2xl">{title}</h1>
        {children}
      </div>
    </main>
  );
}

/** Only addresses inside this app are followed. */
const safeNext = (next: string | null) => (next && /^\/w\/[\w-]+(\/|$|\?)/.test(next) ? next : "/app");

export function Login() {
  const { data: session } = useSession();
  const setSession = useSetSession();
  const [params] = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const next = safeNext(params.get("next"));
  const form = useSubmit(async () => setSession(await api.post<Session>("/auth/login", { email, password })), ["email", "password"]);
  if (session?.user) return <Navigate to={next} replace />;
  return (
    <Frame title="Sign in">
      <form onSubmit={form.onSubmit} className="space-y-4">
        {form.error && <Note tone="bad">{form.error}</Note>}
        <Input label="Email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} error={form.errorOf("email")} />
        <Input label="Password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} error={form.errorOf("password")} />
        <Button type="submit" look="primary" busy={form.busy} className="w-full">
          Sign in
        </Button>
      </form>
      {session?.server.allow_registration && (
        <p className="mt-5 text-muted">
          No account yet?{" "}
          <Link className="link" to="/register">
            Create one
          </Link>
        </p>
      )}
    </Frame>
  );
}

function RegisterForm({ invitation, onDone }: { invitation?: string; onDone?: () => void }) {
  const setSession = useSetSession();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const form = useSubmit(async () => {
    setSession(await api.post<Session>("/auth/register", { name, email, password, invitation: invitation ?? null }));
    onDone?.();
  }, ["name", "email", "password"]);
  return (
    <form onSubmit={form.onSubmit} className="space-y-4">
      {form.error && <Note tone="bad">{form.error}</Note>}
      <Input label="Name" autoComplete="name" required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} error={form.errorOf("name")} />
      <Input label="Email" type="email" autoComplete="email" required maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} error={form.errorOf("email")} />
      <Input label="Password" type="password" autoComplete="new-password" required minLength={10} maxLength={200} value={password} onChange={(e) => setPassword(e.target.value)} error={form.errorOf("password")} hint="At least 10 characters. A few random words work well." />
      <Button type="submit" look="primary" busy={form.busy} className="w-full">
        Create account
      </Button>
    </form>
  );
}

export function Register() {
  const { data: session } = useSession();
  if (session?.user) return <Navigate to="/app" replace />;
  return (
    <Frame title="Create an account">
      {session?.server.allow_registration ? (
        <>
          {session.server.demo_mode && (
            <div className="mb-4">
              <Note tone="warn">This is a public demo. Use a made-up email address and password; accounts and data can be deleted at any time.</Note>
            </div>
          )}
          <RegisterForm />
        </>
      ) : (
        <Note>New accounts are only possible with an invitation. Ask an administrator of your workspace for a link.</Note>
      )}
      <p className="mt-5 text-muted">
        Already registered?{" "}
        <Link className="link" to="/login">
          Sign in
        </Link>
      </p>
    </Frame>
  );
}

/** The token is in the part after #, which browsers never send to a server or write into its logs. */
export function Invite() {
  const { hash } = useLocation();
  const token = hash.slice(1);
  const { data: session, refetch } = useSession();
  const navigate = useNavigate();
  const [login, setLogin] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const setSession = useSetSession();
  const invitation = useQuery({
    queryKey: ["invitation", token],
    enabled: !!token,
    retry: false,
    queryFn: () => api.post<{ workspace: string; role: Role }>("/invitations/preview", { token }),
  });
  const signIn = useSubmit(async () => setSession(await api.post<Session>("/auth/login", { email, password })), ["email", "password"]);
  const accept = useSubmit(async () => {
    await api.post("/invitations/accept", { token });
    await refetch();
    navigate("/app");
  });
  if (!token)
    return (
      <Frame title="Invitation">
        <Note tone="bad">The link is incomplete. Copy the whole address, including the part after #.</Note>
      </Frame>
    );
  if (invitation.isPending) return <Frame title="Invitation"><Loading /></Frame>;
  if (invitation.isError)
    return (
      <Frame title="Invitation">
        <div className="space-y-4">
          <Failure error={invitation.error} />
          <LinkButton to="/app">Go to the app</LinkButton>
        </div>
      </Frame>
    );
  return (
    <Frame title={`Join “${invitation.data.workspace}”`}>
      <p className="mb-5 text-muted">You will join this workspace as {invitation.data.role}.</p>
      {session?.user ? (
        <form onSubmit={accept.onSubmit} className="space-y-3">
          {accept.error && <Note tone="bad">{accept.error}</Note>}
          <p>
            Signed in as <strong className="font-medium">{session.user.email}</strong>
          </p>
          <Button type="submit" look="primary" busy={accept.busy}>
            Join workspace
          </Button>
        </form>
      ) : login ? (
        <form onSubmit={signIn.onSubmit} className="space-y-4">
          {signIn.error && <Note tone="bad">{signIn.error}</Note>}
          <Input label="Email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} error={signIn.errorOf("email")} />
          <Input label="Password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} error={signIn.errorOf("password")} />
          <Button type="submit" look="primary" busy={signIn.busy}>
            Sign in
          </Button>
        </form>
      ) : (
        <>
          <RegisterForm invitation={token} onDone={() => navigate("/app")} />
          <p className="mt-5 text-muted">
            Already registered?{" "}
            <button type="button" className="link" onClick={() => setLogin(true)}>
              Sign in instead
            </button>
          </p>
        </>
      )}
    </Frame>
  );
}
