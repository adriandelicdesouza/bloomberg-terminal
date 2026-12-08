import { Component, type ReactNode } from "react";
import { cssVar } from "../theme/tokens";

interface Props {
  children: ReactNode;
  /** Changing this resets the boundary, so navigating away clears the error. */
  resetKey: string;
}

interface State {
  error: Error | null;
}

/**
 * Keeps one page's render error from blanking the whole terminal. The command line
 * and status bar sit outside this boundary, so the user can still type another code.
 */
export class PageBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidUpdate(prev: Props): void {
    if (prev.resetKey !== this.props.resetKey && this.state.error !== null) {
      this.setState({ error: null });
    }
  }

  render(): ReactNode {
    if (this.state.error !== null) {
      return (
        <div role="alert" style={{ padding: "8px", color: cssVar("text.warning") }}>
          This page could not be shown: {this.state.error.message}. Type another code on the command line.
        </div>
      );
    }
    return this.props.children;
  }
}
