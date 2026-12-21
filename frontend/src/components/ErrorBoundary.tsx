import React from 'react';
import { AlertTriangle, Check, Copy, RefreshCw } from 'lucide-react';
import { safeCopyToClipboard } from '@/lib/clipboard';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';

export interface ErrorBoundaryProps {
  children: React.ReactNode;
  context: string;
  onReset?: () => void;
  compact?: boolean;
}

interface ErrorBoundaryState {
  hasError: boolean;
  error: Error | null;
  componentStack: string;
  timestamp: string;
  copied: boolean;
}

export class ErrorBoundary extends React.Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = {
    hasError: false,
    error: null,
    componentStack: '',
    timestamp: '',
    copied: false,
  };

  static getDerivedStateFromError(error: Error): Partial<ErrorBoundaryState> {
    return {
      hasError: true,
      error,
      timestamp: new Date().toISOString(),
    };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo): void {
    this.setState({
      error,
      componentStack: info.componentStack || '',
      timestamp: new Date().toISOString(),
    });
  }

  private handleReset = () => {
    this.setState({
      hasError: false,
      error: null,
      componentStack: '',
      timestamp: '',
      copied: false,
    });
    this.props.onReset?.();
  };

  private handleCopy = async () => {
    const err = this.state.error;
    const summary = [
      `Context: ${this.props.context}`,
      `Time: ${this.state.timestamp}`,
      `Error: ${err?.name || 'Error'}: ${err?.message || 'Unexpected failure'}`,
      err?.stack ? `Stack:\n${err.stack}` : '',
      this.state.componentStack ? `Component Stack:${this.state.componentStack}` : '',
    ]
      .filter(Boolean)
      .join('\n');

    const ok = await safeCopyToClipboard(summary);
    if (ok) {
      this.setState({ copied: true });
      setTimeout(() => this.setState({ copied: false }), 1600);
    }
  };

  render(): React.ReactNode {
    if (!this.state.hasError) {
      return this.props.children;
    }

    const { context, compact } = this.props;
    const { error, componentStack, timestamp, copied } = this.state;

    return (
      <div
        role="alert"
        className={`rounded-xl border border-destructive/35 bg-destructive/10 text-foreground flex flex-col justify-center ${
          compact ? 'p-3 gap-2 text-xs' : 'p-6 gap-3 max-w-lg mx-auto my-6 shadow-sm'
        }`}
      >
        <div className="flex items-start gap-2.5">
          <div className="p-2 rounded-lg bg-destructive/15 text-destructive shrink-0">
            <AlertTriangle className={compact ? 'w-4 h-4' : 'w-5 h-5'} />
          </div>
          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="font-semibold text-sm text-destructive">Component Error</span>
              <Badge variant="outline" className="text-[10px] border-destructive/35 text-destructive font-mono">
                {context}
              </Badge>
            </div>
            <p className="text-xs text-foreground/90 break-words">
              {error?.message || 'An unexpected rendering error occurred.'}
            </p>
            {timestamp && (
              <p className="text-[10px] font-mono text-muted-foreground">
                {error?.name || 'Error'} • {timestamp}
              </p>
            )}
          </div>
        </div>

        {(error?.stack || componentStack) && (
          <details className="rounded-lg border border-border/60 bg-background/70 px-2.5 py-1.5 text-[10px] font-mono text-muted-foreground">
            <summary className="cursor-pointer select-none font-semibold text-foreground/80">
              Diagnostic context
            </summary>
            <pre className="mt-1.5 max-h-36 overflow-auto whitespace-pre-wrap break-all">
              {[error?.stack, componentStack].filter(Boolean).join('\n')}
            </pre>
          </details>
        )}

        <div className="flex items-center gap-2 flex-wrap">
          <Button
            type="button"
            size="sm"
            variant="default"
            onClick={this.handleReset}
            className="h-7 px-3 text-xs gap-1.5 cursor-pointer"
          >
            <RefreshCw className="w-3 h-3" />
            <span>Retry {context}</span>
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => void this.handleCopy()}
            className="h-7 px-2.5 text-xs gap-1.5 cursor-pointer"
          >
            {copied ? <Check className="w-3 h-3 text-emerald-500" /> : <Copy className="w-3 h-3" />}
            <span>{copied ? 'Copied' : 'Copy details'}</span>
          </Button>
        </div>
      </div>
    );
  }
}
