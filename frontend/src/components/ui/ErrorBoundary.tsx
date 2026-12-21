import { Component, type ErrorInfo, type ReactNode } from 'react';
import { AlertTriangle, RefreshCw, Home } from 'lucide-react';

interface ErrorBoundaryProps {
  children: ReactNode;
}

interface ErrorBoundaryState {
  hasError: boolean;
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { hasError: false };

  static getDerivedStateFromError(): ErrorBoundaryState {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('NEO-Sentinel UI error boundary caught an uncaught render error:', error.name, info.componentStack ? '(component stack captured)' : '');
  }

  private handleReload = () => {
    window.location.reload();
  };

  private handleReturnHome = () => {
    window.location.assign('/');
  };

  render() {
    if (!this.state.hasError) {
      return this.props.children;
    }

    return (
      <div className="min-h-screen flex items-center justify-center bg-[#05070d] text-[#eef3ff] px-6 py-16">
        <div className="max-w-md w-full rounded-2xl border border-[rgba(150,190,255,0.2)] bg-[rgba(11,17,32,0.82)] backdrop-blur-md p-8 text-center shadow-[0_0_40px_rgba(90,200,250,0.08)]">
          <div className="mx-auto mb-5 flex h-12 w-12 items-center justify-center rounded-xl border border-[rgba(255,180,84,0.35)] bg-[rgba(255,180,84,0.1)] text-[#ffb454]">
            <AlertTriangle size={22} />
          </div>
          <div className="font-mono text-[11px] tracking-[0.16em] text-[#8fe0ff] uppercase mb-2">
            Interface Recovery Mode
          </div>
          <h1 className="text-2xl font-bold text-[#eef3ff] mb-3">
            Mission Control View Interrupted
          </h1>
          <p className="text-sm text-[#a9b8d9] leading-relaxed mb-7">
            An unexpected display error prevented this view from rendering. Your backend telemetry and account session remain unaffected.
          </p>
          <div className="flex flex-col sm:flex-row gap-3 justify-center">
            <button
              type="button"
              onClick={this.handleReload}
              className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-full bg-[rgba(90,200,250,0.16)] border border-[rgba(90,200,250,0.4)] text-sm font-semibold text-[#eef3ff] hover:bg-[rgba(90,200,250,0.26)] transition-colors"
            >
              <RefreshCw size={15} /> Reload View
            </button>
            <button
              type="button"
              onClick={this.handleReturnHome}
              className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-full border border-[rgba(150,190,255,0.24)] bg-[rgba(150,190,255,0.05)] text-sm font-semibold text-[#c7d3ee] hover:text-white hover:border-[rgba(150,190,255,0.45)] transition-colors"
            >
              <Home size={15} /> Return Home
            </button>
          </div>
        </div>
      </div>
    );
  }
}
