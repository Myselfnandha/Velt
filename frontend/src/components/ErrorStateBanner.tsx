import React from 'react';
import { AlertTriangle, RefreshCw } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';

export interface ContextualErrorInfo {
  title?: string;
  message: string;
  context: string;
  status?: number;
  endpoint?: string;
  timestamp?: string;
}

interface ErrorStateBannerProps {
  error: ContextualErrorInfo;
  onRetry?: () => void;
  retryLabel?: string;
  compact?: boolean;
  actions?: React.ReactNode;
}

export const ErrorStateBanner: React.FC<ErrorStateBannerProps> = ({
  error,
  onRetry,
  retryLabel = 'Retry',
  compact = false,
  actions,
}) => {
  return (
    <div
      role="alert"
      className={`rounded-xl border border-destructive/30 bg-destructive/10 text-foreground flex flex-col gap-2 ${
        compact ? 'p-2.5 text-xs' : 'p-3.5 text-xs'
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-start gap-2 min-w-0">
          <AlertTriangle className="w-4 h-4 text-destructive shrink-0 mt-0.5" />
          <div className="min-w-0 space-y-1">
            <div className="flex items-center gap-1.5 flex-wrap">
              <span className="font-semibold text-destructive">
                {error.title || 'Request Failed'}
              </span>
              <Badge variant="outline" className="text-[10px] h-4 px-1.5 border-destructive/30 text-destructive font-mono">
                {error.context}
              </Badge>
              {typeof error.status === 'number' && error.status > 0 && (
                <Badge variant="outline" className="text-[10px] h-4 px-1.5 border-border/70 font-mono">
                  HTTP {error.status}
                </Badge>
              )}
            </div>
            <p className="text-foreground/90 break-words leading-relaxed">{error.message}</p>
            {(error.endpoint || error.timestamp) && (
              <p className="text-[10px] font-mono text-muted-foreground break-all">
                {[error.endpoint, error.timestamp].filter(Boolean).join(' • ')}
              </p>
            )}
          </div>
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          {actions}
          {onRetry && (
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={onRetry}
              className="h-7 px-2.5 text-xs gap-1 cursor-pointer border-destructive/35 hover:bg-destructive/15"
            >
              <RefreshCw className="w-3 h-3" />
              <span>{retryLabel}</span>
            </Button>
          )}
        </div>
      </div>
    </div>
  );
};
