import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect } from "react";
import { api, setCsrfToken, whenSignedOut } from "~/api/client";
import type { Role, Session, WorkspaceRef } from "~/api/types";

const KEY = ["session"];

export function useSession() {
  return useQuery({
    queryKey: KEY,
    staleTime: Infinity,
    queryFn: async () => {
      const session = await api.get<Session>("/session");
      setCsrfToken(session.csrf_token);
      return session;
    },
  });
}

/** Replaces the session after signing in or out, and forgets all data of the previous person. */
export function useSetSession() {
  const client = useQueryClient();
  return (session: Session) => {
    setCsrfToken(session.csrf_token);
    client.removeQueries({ predicate: (query) => query.queryKey[0] !== KEY[0] });
    client.setQueryData(KEY, session);
  };
}

export function useSignedOutListener() {
  const client = useQueryClient();
  useEffect(() => whenSignedOut(() => void client.invalidateQueries({ queryKey: KEY })), [client]);
}

const ROLES: Role[] = ["viewer", "analyst", "admin", "owner"];

export type Workspace = WorkspaceRef & {
  /** Address of the API for this workspace. */
  api: (path: string) => string;
  /** Address of a page of this workspace. */
  to: (path: string) => string;
  can: (role: Role) => boolean;
};

export function describeWorkspace(ref: WorkspaceRef): Workspace {
  return {
    ...ref,
    api: (path) => `/workspaces/${ref.id}${path}`,
    to: (path) => `/w/${ref.id}${path}`,
    can: (role) => ROLES.indexOf(ref.role) >= ROLES.indexOf(role),
  };
}

export const WorkspaceContext = createContext<Workspace | null>(null);

export function useWorkspace(): Workspace {
  const found = useContext(WorkspaceContext);
  if (!found) throw new Error("useWorkspace is only available inside a workspace");
  return found;
}
