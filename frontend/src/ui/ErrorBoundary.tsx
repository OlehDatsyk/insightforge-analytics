import { Component, type ReactNode } from "react";
import { Button } from "./basics";

export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="mx-auto max-w-lg space-y-4 p-6 pt-24">
        <h1 className="text-2xl">This page could not be shown</h1>
        <p className="text-muted">Your data is safe on the server. Load the page again, and if it happens once more, open another page.</p>
        <Button look="primary" onClick={() => window.location.reload()}>
          Load again
        </Button>
      </div>
    );
  }
}
