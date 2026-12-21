import React from 'react';
import { CheckCircle2, Clock, Loader2, ShieldCheck } from 'lucide-react';
import { Badge } from '@/components/ui/badge';

export const QrExpiryBar: React.FC<{
  remainingSecs: number;
  totalSecs: number;
  progressPct: number;
  scanned?: boolean;
}> = ({ remainingSecs, progressPct, scanned = false }) => {
  if (scanned) {
    return (
      <div className="flex flex-col items-center gap-1.5 w-full max-w-[232px] animate-in fade-in duration-200">
        <Badge
          variant="outline"
          className="bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 border-emerald-500/40 text-[11px] px-2.5 py-0.5 gap-1.5"
        >
          <CheckCircle2 className="w-3.5 h-3.5 animate-pulse" />
          <span>QR Scanned — Verifying session...</span>
        </Badge>
      </div>
    );
  }

  const isCritical = remainingSecs <= 5;
  const isWarning = remainingSecs <= 10;

  return (
    <div className="flex flex-col items-center gap-1.5 w-full max-w-[232px]">
      <div className="flex items-center justify-between w-full text-[11px] font-medium px-0.5">
        <span className="inline-flex items-center gap-1 text-muted-foreground">
          <Clock
            className={`w-3 h-3 ${
              isCritical ? 'text-rose-600 dark:text-rose-400 animate-pulse' : isWarning ? 'text-amber-600 dark:text-amber-400' : 'text-primary'
            }`}
          />
          <span>QR Code Timeout</span>
        </span>
        <span
          className={`font-mono font-semibold tabular-nums ${
            isCritical ? 'text-rose-600 dark:text-rose-400' : isWarning ? 'text-amber-600 dark:text-amber-400' : 'text-foreground'
          }`}
        >
          {remainingSecs}s
        </span>
      </div>
      <div className="w-full h-1.5 rounded-full bg-muted overflow-hidden">
        <div
          className={`h-full transition-all duration-500 ease-linear rounded-full ${
            isCritical ? 'bg-rose-500' : isWarning ? 'bg-amber-500' : 'bg-emerald-500'
          }`}
          style={{ width: `${progressPct}%` }}
        />
      </div>
    </div>
  );
};

export const QrScannedOverlay: React.FC<{
  title?: string;
  subtitle?: string;
}> = ({
  title = 'QR Code Scanned!',
  subtitle = 'Authorizing Telegram session...',
}) => (
  <div className="absolute inset-0 bg-background/95 backdrop-blur-md rounded-2xl flex flex-col items-center justify-center p-4 text-center gap-2.5 animate-in fade-in zoom-in-95 duration-200">
    <div className="relative flex items-center justify-center">
      <span className="absolute w-12 h-12 rounded-full bg-emerald-500/20 animate-ping" />
      <div className="w-11 h-11 rounded-full bg-emerald-500/15 border border-emerald-500/40 text-emerald-600 dark:text-emerald-400 flex items-center justify-center">
        <CheckCircle2 className="w-6 h-6" />
      </div>
    </div>
    <div className="text-sm font-bold text-foreground">{title}</div>
    <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
      <Loader2 className="w-3.5 h-3.5 animate-spin text-primary" />
      <span>{subtitle}</span>
    </div>
  </div>
);

export const TwoFactorStatusBanner: React.FC<{
  fromQr?: boolean;
  loading?: boolean;
}> = ({ fromQr = false, loading = false }) => (
  <div className="space-y-2">
    {fromQr && (
      <div className="flex items-center gap-2 px-3 py-2 rounded-lg bg-emerald-500/10 border border-emerald-500/35 text-xs text-emerald-700 dark:text-emerald-400">
        <CheckCircle2 className="w-4 h-4 shrink-0" />
        <span>QR Code scanned successfully. Enter your 2FA Cloud Password to finish.</span>
      </div>
    )}
    {loading && (
      <div className="flex items-center gap-2.5 px-3 py-2.5 rounded-lg bg-primary/10 border border-primary/30 text-xs text-foreground animate-in fade-in duration-150">
        <Loader2 className="w-4 h-4 animate-spin text-primary shrink-0" />
        <div className="min-w-0">
          <div className="font-semibold flex items-center gap-1.5">
            <ShieldCheck className="w-3.5 h-3.5 text-primary shrink-0" />
            <span>Verifying 2FA Password...</span>
          </div>
          <div className="text-[11px] text-muted-foreground">
            Completing Telegram SRP handshake and connecting session...
          </div>
        </div>
      </div>
    )}
  </div>
);
