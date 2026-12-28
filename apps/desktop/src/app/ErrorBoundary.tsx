import { Component, type ErrorInfo, type ReactNode } from "react";

interface ErrorBoundaryProps {
  children: ReactNode;
  scope?: string;
}

interface ErrorBoundaryState {
  error: Error | null;
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  override state: ErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error };
  }

  override componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error(`[ErrorBoundary:${this.props.scope ?? "app"}]`, error, info.componentStack);
  }

  private reset = () => {
    this.setState({ error: null });
  };

  override render(): ReactNode {
    const { error } = this.state;
    if (!error) return this.props.children;
    const isApp = !this.props.scope || this.props.scope === "app";
    return (
      <div className={isApp ? "error-boundary-shell" : "error-boundary-pane"} role="alert">
        <h2>{isApp ? "界面遇到未预期错误" : "当前面板渲染失败"}</h2>
        <p>{error.message || "发生了未知错误。"}</p>
        <div className="error-boundary-actions">
          <button type="button" className="button-secondary" onClick={this.reset}>
            重试渲染
          </button>
          {isApp ? (
            <button type="button" className="button-primary" onClick={() => window.location.reload()}>
              重新加载窗口
            </button>
          ) : null}
        </div>
      </div>
    );
  }
}
