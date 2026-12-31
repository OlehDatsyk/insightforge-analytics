import { useTitle } from "~/lib/hooks";
import { LinkButton } from "~/ui/basics";

export function NotFound() {
  useTitle("Page not found");
  return (
    <div className="mx-auto max-w-lg space-y-4 p-6 pt-20">
      <h1 className="text-2xl">There is no page at this address</h1>
      <p className="text-muted">It may have been deleted, or it belongs to a workspace you are not a member of.</p>
      <LinkButton to="/app" look="primary">
        Go to your workspace
      </LinkButton>
    </div>
  );
}
