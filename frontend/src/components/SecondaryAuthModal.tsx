import React, { useCallback, useState, useEffect, useRef } from 'react';
import { api } from '@/services/api';
import type { SecondaryAuthStatus, TurboLinkedAccount } from '@/types';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import {
  ArrowLeft,
  CheckCircle2,
  FileCode,
  KeyRound,
  Loader2,
  Lock,
  LogOut,
  Phone,
  Plus,
  QrCode,
  RefreshCw,
  ShieldAlert,
  Smartphone,
  Sparkles,
  Zap,
} from 'lucide-react';
import {
  QrExpiryBar,
  QrScannedOverlay,
  TwoFactorStatusBanner,
} from '@/components/QrStatusIndicator';
import { useQrCountdown } from '@/hooks/useQrCountdown';

interface SecondaryAuthModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  status: SecondaryAuthStatus | null;
  initialMode?: 'manage' | 'add';
  onSuccess: () => void;
  addToast: (toast: { type: 'success' | 'error' | 'info' | 'warning'; title: string; message: string }) => void;
}

export const SecondaryAuthModal: React.FC<SecondaryAuthModalProps> = ({
  open,
  onOpenChange,
  status,
  initialMode = 'manage',
  onSuccess,
  addToast,
}) => {
  const connectedAccounts: TurboLinkedAccount[] = React.useMemo(() => {
    if (status?.accounts && status.accounts.length > 0) {
      return status.accounts;
    }
    if (status?.authenticated && status.user) {
      return [{ ...status.user, slot: status.user.slot ?? 2 }];
    }
    return [];
  }, [status]);

  const maxExtraAccounts = status?.max_extra_accounts ?? 2;
  const primaryAuthed = status?.primary_authenticated;
  const canAddAnother = primaryAuthed === false || connectedAccounts.length < maxExtraAccounts;
  const nextSlotNumber = React.useMemo(() => {
    if (primaryAuthed === false) return 1;
    const used = new Set(connectedAccounts.map((a) => a.slot));
    if (!used.has(2)) return 2;
    if (!used.has(3)) return 3;
    return connectedAccounts.length + 2;
  }, [connectedAccounts, primaryAuthed]);

  const [viewMode, setViewMode] = useState<'manage' | 'add'>('add');
  const [tab, setTab] = useState<'qr' | 'otp' | 'session'>('qr');
  const [step, setStep] = useState<'phone' | 'code' | '2fa'>('phone');
  const [twoFactorOrigin, setTwoFactorOrigin] = useState<'qr' | 'otp'>('otp');
  const [twoFactorHint, setTwoFactorHint] = useState<string | null>(null);
  const [phone, setPhone] = useState('');
  const [code, setCode] = useState('');
  const [phoneCodeHash, setPhoneCodeHash] = useState('');
  const [password, setPassword] = useState('');
  const [sessionString, setSessionString] = useState('');
  const [loading, setLoading] = useState(false);
  const [disconnectingSlot, setDisconnectingSlot] = useState<number | null>(null);
  const [confirmDisconnectSlot, setConfirmDisconnectSlot] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  // QR Code State
  const [qrImage, setQrImage] = useState<string | null>(null);
  const [qrLoading, setQrLoading] = useState(false);
  const [qrExpired, setQrExpired] = useState(false);
  const [qrError, setQrError] = useState<string | null>(null);
  const [qrExpiresAt, setQrExpiresAt] = useState<number | null>(null);
  const [qrExpiresIn, setQrExpiresIn] = useState<number | null>(null);
  const [qrScanned, setQrScanned] = useState(false);
  const [isApproving, setIsApproving] = useState(false);
  const pollTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const approveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const qrStartInFlightRef = useRef(false);
  const wasOpenRef = useRef(false);
  const modalOpenRef = useRef(open);
  useEffect(() => {
    modalOpenRef.current = open;
  }, [open]);

  const isQrTimerActive =
    open &&
    viewMode === 'add' &&
    tab === 'qr' &&
    step !== '2fa' &&
    Boolean(qrImage) &&
    !qrExpired &&
    !qrError &&
    !qrScanned &&
    !isApproving;

  const { remainingSecs, totalSecs, progressPct } = useQrCountdown({
    active: isQrTimerActive,
    expiresAt: qrExpiresAt,
    expiresIn: qrExpiresIn,
    onExpire: () => setQrExpired(true),
  });

  const resetForm = useCallback(() => {
    setTab('qr');
    setStep('phone');
    setTwoFactorOrigin('otp');
    setTwoFactorHint(null);
    setPhone('');
    setCode('');
    setPhoneCodeHash('');
    setPassword('');
    setSessionString('');
    setError(null);
    setConfirmDisconnectSlot(null);
    setQrImage(null);
    setQrLoading(false);
    setQrExpired(false);
    setQrError(null);
    setQrExpiresAt(null);
    setQrExpiresIn(null);
    setQrScanned(false);
    setIsApproving(false);
    qrStartInFlightRef.current = false;
  }, []);

  const clearQrTimer = useCallback(() => {
    if (pollTimerRef.current) {
      clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    if (approveTimerRef.current) {
      clearTimeout(approveTimerRef.current);
      approveTimerRef.current = null;
    }
  }, []);

  useEffect(() => {
    if (open) {
      wasOpenRef.current = true;
      const targetView = connectedAccounts.length === 0 || initialMode === 'add' ? 'add' : 'manage';
      Promise.resolve().then(() => {
        if (!modalOpenRef.current) return;
        setViewMode(targetView);
        resetForm();
      });
    } else if (wasOpenRef.current) {
      wasOpenRef.current = false;
      clearQrTimer();
      api.cancelAddTurboAuth().catch(() => {});
    }
  }, [open, initialMode, connectedAccounts.length, clearQrTimer, resetForm]);

  const handleStartQr = useCallback(async () => {
    if (qrStartInFlightRef.current) return;
    qrStartInFlightRef.current = true;
    clearQrTimer();
    setQrLoading(true);
    setQrExpired(false);
    setQrError(null);
    setQrScanned(false);
    setIsApproving(false);
    setError(null);

    try {
      const res = await api.startAddTurboQrLogin();
      if (!modalOpenRef.current) return;
      if (res.qr_image) {
        setQrImage(res.qr_image);
      }
      setQrExpiresAt(typeof res.expires_at === 'number' ? res.expires_at : null);
      setQrExpiresIn(typeof res.expires_in === 'number' ? res.expires_in : 30);
      if (res.status === 'success' || res.status === 'authorized') {
        const isPrimarySlot = res.slot === 1;
        addToast({
          type: 'success',
          title: isPrimarySlot ? 'Primary Account Linked!' : 'Turbo Account Linked!',
          message: isPrimarySlot
            ? 'Slot #1 (Primary Account) connected successfully.'
            : `Account slot #${res.slot || nextSlotNumber} added to Multi-Account Turbo.`,
        });
        onSuccess();
        onOpenChange(false);
        resetForm();
      }
    } catch (err: any) {
      if (modalOpenRef.current) {
        setQrError(err.message || 'Failed to generate QR code');
      }
    } finally {
      qrStartInFlightRef.current = false;
      setQrLoading(false);
    }
  }, [addToast, clearQrTimer, nextSlotNumber, onOpenChange, onSuccess, resetForm]);

  // Multi-Account QR polling lifecycle whenever actively in 'add' view on the QR tab
  useEffect(() => {
    if (!open || viewMode !== 'add' || tab !== 'qr' || step === '2fa' || qrExpired || qrError) {
      clearQrTimer();
      return;
    }

    if (!qrImage && !qrLoading && !qrStartInFlightRef.current) {
      void handleStartQr();
    }

    pollTimerRef.current = setInterval(async () => {
      try {
        const res = await api.getAddTurboQrStatus();
        if (typeof res.expires_at === 'number') setQrExpiresAt(res.expires_at);
        if (typeof res.expires_in === 'number') setQrExpiresIn(res.expires_in);
        if (res.status === 'scanned') {
          setQrScanned(true);
        } else if (res.status === 'success' || res.status === 'authorized') {
          clearQrTimer();
          setQrScanned(true);
          setIsApproving(true);
          const isPrimarySlot = res.slot === 1;
          approveTimerRef.current = setTimeout(() => {
            if (!modalOpenRef.current) return;
            addToast({
              type: 'success',
              title: isPrimarySlot ? 'Primary Account Linked!' : 'Turbo Account Linked!',
              message: isPrimarySlot
                ? 'Slot #1 (Primary Account) is now connected.'
                : `Account slot #${res.slot || nextSlotNumber} is now active in Multi-Account Turbo.`,
            });
            setIsApproving(false);
            onSuccess();
            onOpenChange(false);
            resetForm();
          }, 800);
        } else if (res.status === '2fa_required') {
          clearQrTimer();
          setQrScanned(true);
          addToast({
            type: 'info',
            title: 'QR Scanned • 2FA Required',
            message: 'QR verified! Enter your 2FA password to complete linking.',
          });
          setTwoFactorOrigin('qr');
          setTwoFactorHint(res.hint || null);
          setPassword('');
          setError(null);
          setTab('otp');
          setStep('2fa');
        } else if (res.status === 'expired') {
          clearQrTimer();
          setQrScanned(false);
          setQrExpired(true);
        } else if (res.status === 'error') {
          clearQrTimer();
          setQrScanned(false);
          const msg = res.message || 'QR session error. Please refresh.';
          setQrError(msg);
          setError(msg);
          if (res.duplicate_account) {
            addToast({
              type: 'error',
              title: 'Duplicate Telegram Account',
              message: msg,
            });
          }
        }
      } catch {
        // Silent poll error
      }
    }, 1500);

    return () => clearQrTimer();
  }, [
    open,
    viewMode,
    tab,
    step,
    qrExpired,
    qrImage,
    qrLoading,
    qrError,
    addToast,
    clearQrTimer,
    handleStartQr,
    nextSlotNumber,
    onOpenChange,
    onSuccess,
    resetForm,
  ]);

  const handleSendCode = async (e: React.FormEvent) => {
    e.preventDefault();
    if (loading || !phone.trim()) return;

    setLoading(true);
    setError(null);

    try {
      const res = await api.sendAddTurboCode(phone.trim());
      setPhoneCodeHash(res.phone_code_hash);
      setStep('code');
      addToast({
        type: 'info',
        title: 'Verification Code Sent',
        message: 'A login code was sent to your Telegram account devices.',
      });
    } catch (err: any) {
      setError(err.message || 'Failed to send login code');
      addToast({ type: 'error', title: 'Error', message: err.message });
    } finally {
      setLoading(false);
    }
  };

  const handleSignIn = async (e: React.FormEvent) => {
    e.preventDefault();
    if (loading || !code.trim()) return;

    setLoading(true);
    setError(null);

    try {
      const res = await api.signInAddTurbo(phone.trim(), code.trim(), phoneCodeHash);
      if (res.status === 'authorized' || res.authenticated) {
        const isPrimarySlot = res.slot === 1;
        addToast({
          type: 'success',
          title: isPrimarySlot ? 'Primary Account Linked!' : 'Turbo Account Linked!',
          message: isPrimarySlot
            ? 'Slot #1 (Primary Account) connected successfully.'
            : `Account slot #${res.slot || nextSlotNumber} added to Multi-Account Turbo.`,
        });
        onSuccess();
        onOpenChange(false);
        resetForm();
      } else if (res.status === '2fa_required') {
        setTwoFactorOrigin('otp');
        setTwoFactorHint(res.hint || null);
        setPassword('');
        setStep('2fa');
      }
    } catch (err: any) {
      if (err.message && err.message.toLowerCase().includes('2fa')) {
        setTwoFactorOrigin('otp');
        setStep('2fa');
      } else {
        setError(err.message || 'Verification failed. Please check the code.');
        addToast({ type: 'error', title: 'Sign-In Rejected', message: err.message });
      }
    } finally {
      setLoading(false);
    }
  };

  const handle2FA = async (e: React.FormEvent) => {
    e.preventDefault();
    if (loading || !password.trim()) return;

    setLoading(true);
    setError(null);

    try {
      const res = await api.verifyAddTurbo2FA(password.trim());
      if (res.status === 'authorized' || res.authenticated) {
        const isPrimarySlot = res.slot === 1;
        addToast({
          type: 'success',
          title: isPrimarySlot ? 'Primary Account Linked!' : 'Turbo Account Linked!',
          message: isPrimarySlot
            ? 'Slot #1 (Primary Account) connected successfully.'
            : `Account slot #${res.slot || nextSlotNumber} added to Multi-Account Turbo.`,
        });
        onSuccess();
        onOpenChange(false);
        resetForm();
      }
    } catch (err: any) {
      const msg = err.message || 'Incorrect 2FA password';
      const isExpired = err?.status === 410 || msg.toLowerCase().includes('expired');
      if (isExpired) {
        setPassword('');
        setTwoFactorHint(null);
        if (twoFactorOrigin === 'qr') {
          setTab('qr');
          setStep('phone');
          setQrImage(null);
          setQrExpired(false);
          setQrError(null);
        } else {
          setStep('phone');
        }
      }
      setError(msg);
      addToast({ type: 'error', title: isExpired ? 'Session Expired' : '2FA Rejected', message: msg });
    } finally {
      setLoading(false);
    }
  };

  const handleImportSession = async (e: React.FormEvent) => {
    e.preventDefault();
    if (loading || !sessionString.trim()) return;

    setLoading(true);
    setError(null);

    try {
      const res = await api.importAddTurboSessionString(sessionString.trim());
      if (res.status === 'authorized') {
        const isPrimarySlot = res.slot === 1;
        addToast({
          type: 'success',
          title: isPrimarySlot ? 'Primary Account Linked!' : 'Turbo Account Linked!',
          message: isPrimarySlot
            ? 'Slot #1 (Primary Account) imported and connected.'
            : `Account slot #${res.slot || nextSlotNumber} imported and pooling enabled.`,
        });
        onSuccess();
        onOpenChange(false);
        resetForm();
      }
    } catch (err: any) {
      setError(err.message || 'Failed to import session string');
      addToast({ type: 'error', title: 'Import Rejected', message: err.message });
    } finally {
      setLoading(false);
    }
  };

  const handleDisconnectSlot = async (slot: number) => {
    setConfirmDisconnectSlot(null);
    setDisconnectingSlot(slot);
    setError(null);
    try {
      await api.logoutTurboSlot(slot);
      onSuccess();
      addToast({
        type: 'info',
        title: `Account #${slot} Disconnected`,
        message: 'Removed Telegram account from Multi-Account Turbo pool.',
      });
      if (connectedAccounts.length <= 1) {
        onOpenChange(false);
        resetForm();
      }
    } catch (err: any) {
      addToast({ type: 'error', title: 'Error', message: err.message });
    } finally {
      setDisconnectingSlot(null);
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(val) => {
        onOpenChange(val);
        if (!val) clearQrTimer();
      }}
    >
      <DialogContent className="sm:max-w-md bg-card/95 backdrop-blur-xl border-border shadow-2xl">
        <DialogHeader>
          <div className="flex items-center gap-2 mb-1">
            <div className="p-2 rounded-lg bg-amber-500/10 text-amber-500">
              <Zap className="w-5 h-5 fill-amber-500/20" />
            </div>
            <div>
              <DialogTitle className="text-base font-semibold text-foreground flex items-center gap-2 pr-8 flex-wrap">
                {viewMode === 'add' && connectedAccounts.length > 0
                  ? 'Add Another Turbo Account'
                  : 'Multi-Account Throughput Pooling'}
                <Badge variant="outline" className="text-[10px] bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/30">
                  {connectedAccounts.length + 1}x Pool
                </Badge>
              </DialogTitle>
              <DialogDescription className="text-xs text-muted-foreground">
                Pool distinct Telegram MTProto sessions to accelerate chunk downloads and avoid single-account flood limits.
              </DialogDescription>
            </div>
          </div>
        </DialogHeader>

        {viewMode === 'manage' && connectedAccounts.length > 0 ? (
          /* Connected Multi-Account List + Add Another Account Workflow */
          <div className="space-y-4 py-2">
            <div className="space-y-2.5 max-h-64 overflow-y-auto pr-1 scrollbar-thin">
              {connectedAccounts.map((acc) => (
                <div
                  key={acc.slot}
                  className="p-3.5 rounded-xl border border-emerald-500/20 bg-emerald-500/10 flex items-center justify-between gap-3"
                >
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400 shrink-0" />
                      <span className="text-xs text-foreground font-semibold truncate">
                        {acc.name || acc.first_name || `Telegram User #${acc.slot}`}
                      </span>
                      <Badge variant="outline" className="text-[9px] py-0 px-1.5 bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/30">
                        Account #{acc.slot}
                      </Badge>
                      {acc.is_premium && (
                        <Badge variant="outline" className="text-[9px] py-0 px-1.5 bg-primary/10 text-primary border-primary/20">
                          <Sparkles className="w-2.5 h-2.5 mr-0.5" /> Premium
                        </Badge>
                      )}
                    </div>
                    <div className="flex items-center gap-2 text-[11px] text-muted-foreground font-mono">
                      {acc.username && <span>@{acc.username}</span>}
                      {acc.phone && <span>{acc.phone}</span>}
                    </div>
                  </div>
                  {confirmDisconnectSlot === acc.slot ? (
                    <div className="flex items-center gap-1.5 shrink-0">
                      <Button
                        variant="destructive"
                        size="sm"
                        onClick={() => handleDisconnectSlot(acc.slot)}
                        disabled={disconnectingSlot === acc.slot}
                        className="h-7 px-2 text-[11px] cursor-pointer"
                      >
                        {disconnectingSlot === acc.slot ? '...' : 'Confirm'}
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => setConfirmDisconnectSlot(null)}
                        disabled={disconnectingSlot === acc.slot}
                        className="h-7 px-2 text-[11px] cursor-pointer"
                      >
                        Cancel
                      </Button>
                    </div>
                  ) : (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setConfirmDisconnectSlot(acc.slot)}
                      disabled={disconnectingSlot === acc.slot}
                      className="shrink-0 h-8 px-2.5 text-[11px] text-destructive border-destructive/20 hover:bg-destructive/10 cursor-pointer"
                      title={`Disconnect Account #${acc.slot}`}
                      aria-label={`Remove Account #${acc.slot}`}
                    >
                      <LogOut className="w-3.5 h-3.5 mr-1" />
                      Remove
                    </Button>
                  )}
                </div>
              ))}
            </div>

            <div className="text-xs text-muted-foreground bg-accent/30 p-3 rounded-lg border border-border">
              💡 Distinct Telegram accounts pool chunks in parallel and fall back seamlessly on private channels. Duplicate accounts are automatically blocked.
            </div>

            {canAddAnother && (
              <Button
                variant="default"
                size="sm"
                onClick={() => {
                  resetForm();
                  setViewMode('add');
                }}
                className="w-full text-xs cursor-pointer bg-gradient-to-r from-amber-500 to-amber-600 hover:from-amber-600 hover:to-amber-700 text-white border-0 shadow-sm"
              >
                <Plus className="w-3.5 h-3.5 mr-1.5" />
                Add Another Account
              </Button>
            )}
          </div>
        ) : (
          /* Add Another Account Form */
          <div className="space-y-4 py-2">
            {connectedAccounts.length > 0 && (
              <div className="flex items-center justify-between">
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    clearQrTimer();
                    api.cancelAddTurboAuth().catch(() => {});
                    resetForm();
                    setViewMode('manage');
                  }}
                  className="h-7 px-2 text-xs text-muted-foreground hover:text-foreground cursor-pointer"
                >
                  <ArrowLeft className="w-3.5 h-3.5 mr-1" />
                  Connected Accounts ({connectedAccounts.length})
                </Button>
                <span className="text-[11px] text-muted-foreground font-mono">
                  {nextSlotNumber === 1 ? 'Next: Account #1 (Primary)' : `Next: Account #${nextSlotNumber}`}
                </span>
              </div>
            )}

            <div className="p-2.5 rounded-xl bg-amber-500/10 border border-amber-500/25 text-[11px] text-amber-800 dark:text-amber-300 flex items-center gap-2">
              <ShieldAlert className="w-3.5 h-3.5 shrink-0" />
              <span>
                {primaryAuthed === false
                  ? 'No Primary account signed in yet — your 1st login sets Primary (#1), then up to 2 Turbo accounts (3 total). Must be a different Telegram account.'
                  : 'Must be a different Telegram account from any already signed-in account (max 3 total).'}
              </span>
            </div>

            {/* Tabs: QR Code vs Phone OTP vs Session String */}
            <div className="grid grid-cols-3 gap-1 p-1 bg-accent/40 rounded-xl border border-border">
              <button
                type="button"
                disabled={loading}
                onClick={async () => {
                  if (loading || tab === 'qr') return;
                  await api.cancelAddTurboAuth().catch(() => {});
                  setTab('qr');
                  setStep('phone');
                  setPassword('');
                  setTwoFactorHint(null);
                  setError(null);
                  setQrError(null);
                  setQrExpired(false);
                  setQrImage(null);
                }}
                className={`py-1.5 px-2 rounded-lg text-xs font-medium transition-all flex items-center justify-center gap-1.5 ${
                  loading ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'
                } ${
                  tab === 'qr'
                    ? 'bg-card text-foreground shadow-xs font-semibold'
                    : 'text-muted-foreground hover:text-foreground'
                }`}
              >
                <QrCode className="w-3.5 h-3.5 text-primary" />
                Scan QR
              </button>
              <button
                type="button"
                disabled={loading}
                onClick={async () => {
                  if (loading || tab === 'otp') return;
                  clearQrTimer();
                  await api.cancelAddTurboAuth().catch(() => {});
                  setTab('otp');
                  setStep('phone');
                  setPassword('');
                  setTwoFactorHint(null);
                  setError(null);
                }}
                className={`py-1.5 px-2 rounded-lg text-xs font-medium transition-all flex items-center justify-center gap-1.5 ${
                  loading ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'
                } ${
                  tab === 'otp'
                    ? 'bg-card text-foreground shadow-xs font-semibold'
                    : 'text-muted-foreground hover:text-foreground'
                }`}
              >
                <Phone className="w-3.5 h-3.5 text-primary" />
                Phone OTP
              </button>
              <button
                type="button"
                disabled={loading}
                onClick={async () => {
                  if (loading || tab === 'session') return;
                  clearQrTimer();
                  await api.cancelAddTurboAuth().catch(() => {});
                  setTab('session');
                  setStep('phone');
                  setPassword('');
                  setTwoFactorHint(null);
                  setError(null);
                }}
                className={`py-1.5 px-2 rounded-lg text-xs font-medium transition-all flex items-center justify-center gap-1.5 ${
                  loading ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'
                } ${
                  tab === 'session'
                    ? 'bg-card text-foreground shadow-xs font-semibold'
                    : 'text-muted-foreground hover:text-foreground'
                }`}
              >
                <FileCode className="w-3.5 h-3.5 text-primary" />
                String
              </button>
            </div>

            {error && (
              <div className="p-3 rounded-xl bg-destructive/10 border border-destructive/20 text-xs text-destructive">
                {error}
              </div>
            )}

            {/* TAB 1: QR Code Scanner */}
            {tab === 'qr' && (
              <div className="space-y-4">
                <div className="flex flex-col items-center justify-center">
                  <div className="relative p-3.5 bg-white rounded-2xl shadow-xl border border-border flex items-center justify-center">
                    {qrLoading && !qrImage ? (
                      <div className="w-52 h-52 flex flex-col items-center justify-center gap-2.5 text-slate-800">
                        <RefreshCw className="w-7 h-7 animate-spin text-primary" />
                        <span className="text-xs font-medium">Generating QR code...</span>
                      </div>
                    ) : qrImage ? (
                      <img
                        src={qrImage}
                        alt="Secondary Account QR Login"
                        className={`w-52 h-52 object-contain rounded-lg transition-opacity duration-200 ${
                          qrExpired ? 'opacity-20 blur-[1px]' : 'opacity-100'
                        }`}
                      />
                    ) : (
                      <div className="w-52 h-52 flex flex-col items-center justify-center gap-2 text-slate-600">
                        <QrCode className="w-10 h-10 text-slate-400" />
                        <span className="text-xs text-slate-500">No QR code</span>
                      </div>
                    )}

                    {/* QR Scanned / Approving Overlay */}
                    {(qrScanned || isApproving) && !qrExpired && (
                      <QrScannedOverlay
                        title={isApproving ? 'Turbo Account Approved!' : 'QR Code Scanned!'}
                        subtitle={
                          isApproving
                            ? 'Linking account & activating Multi-Account Turbo...'
                            : 'Waiting for Telegram confirmation...'
                        }
                      />
                    )}

                    {/* Expired Overlay */}
                    {qrExpired && (
                      <div className="absolute inset-0 bg-background/80 backdrop-blur-xs rounded-2xl flex flex-col items-center justify-center p-4 text-center gap-2.5">
                        <Badge variant="outline" className="bg-destructive/10 text-destructive border-destructive/20">
                          QR Expired
                        </Badge>
                        <p className="text-xs text-muted-foreground">Code expired for security.</p>
                        <Button
                          size="sm"
                          onClick={handleStartQr}
                          className="gap-1.5 cursor-pointer text-xs"
                        >
                          <RefreshCw className="w-3.5 h-3.5" />
                          Refresh Code
                        </Button>
                      </div>
                    )}
                  </div>

                  {/* Live Expiry Countdown & Scan State Bar */}
                  {qrImage && !qrExpired && !qrError && (
                    <div className="mt-3 w-full flex justify-center">
                      <QrExpiryBar
                        remainingSecs={remainingSecs}
                        totalSecs={totalSecs}
                        progressPct={progressPct}
                        scanned={qrScanned || isApproving}
                      />
                    </div>
                  )}
                </div>

                {qrError && (
                  <div className="p-3 rounded-lg bg-destructive/10 border border-destructive/20 text-xs text-destructive text-center">
                    {qrError}
                    <Button
                      variant="link"
                      size="sm"
                      onClick={handleStartQr}
                      className="text-xs text-primary underline ml-2 p-0 h-auto cursor-pointer"
                    >
                      Try Again
                    </Button>
                  </div>
                )}

                {/* Steps instructions */}
                <div className="p-3 rounded-xl bg-accent/30 border border-border space-y-2">
                  <div className="text-xs font-semibold text-foreground flex items-center gap-1.5">
                    <Smartphone className="w-3.5 h-3.5 text-primary" />
                    How to link secondary account:
                  </div>
                  <ol className="text-[11px] text-muted-foreground space-y-1 list-decimal list-inside pl-1 leading-relaxed">
                    <li>Open <strong>Telegram</strong> on your secondary device</li>
                    <li>Go to <strong>Settings → Devices → Link Desktop Device</strong></li>
                    <li>Scan this code to enable <strong>Multi-Account Parallel Streaming</strong></li>
                  </ol>
                </div>
              </div>
            )}

            {/* TAB 2: Phone OTP Form */}
            {tab === 'otp' && (
              <>
                {step === 'phone' && (
                  <form onSubmit={handleSendCode} className="space-y-3.5">
                    <div className="space-y-1.5">
                      <label htmlFor="sec-auth-phone" className="text-xs font-medium text-foreground">Secondary Phone Number</label>
                      <Input
                        id="sec-auth-phone"
                        type="tel"
                        placeholder="+1 234 567 8900"
                        value={phone}
                        onChange={(e) => setPhone(e.target.value)}
                        className="text-xs font-mono"
                        autoFocus
                        disabled={loading}
                      />
                      <p className="text-[11px] text-muted-foreground">
                        Include country code (e.g., +1, +91, +44).
                      </p>
                    </div>

                    <Button type="submit" disabled={loading || !phone.trim()} className="w-full text-xs cursor-pointer">
                      {loading ? 'Sending Code...' : 'Send Verification Code'}
                    </Button>
                  </form>
                )}

                {step === 'code' && (
                  <form onSubmit={handleSignIn} className="space-y-3.5">
                    <div className="space-y-1.5">
                      <label htmlFor="sec-auth-code" className="text-xs font-medium text-foreground">Telegram Login Code</label>
                      <Input
                        id="sec-auth-code"
                        type="text"
                        placeholder="12345"
                        value={code}
                        onChange={(e) => setCode(e.target.value)}
                        className="text-xs font-mono tracking-widest text-center text-base"
                        autoFocus
                        disabled={loading}
                      />
                      <p className="text-[11px] text-muted-foreground text-center">
                        Code sent to your secondary Telegram account.
                      </p>
                    </div>

                    <div className="flex gap-2">
                      <Button
                        type="button"
                        variant="outline"
                        onClick={() => setStep('phone')}
                        disabled={loading}
                        className="w-1/3 text-xs cursor-pointer"
                      >
                        Back
                      </Button>
                      <Button type="submit" disabled={loading || !code.trim()} className="w-2/3 text-xs cursor-pointer">
                        {loading ? 'Verifying...' : 'Sign In'}
                      </Button>
                    </div>
                  </form>
                )}

                {step === '2fa' && (
                  <form onSubmit={handle2FA} className="space-y-3.5">
                    <TwoFactorStatusBanner fromQr={twoFactorOrigin === 'qr'} loading={loading} />
                    <div className="space-y-1.5">
                      <label htmlFor="sec-auth-2fa" className="text-xs font-medium text-foreground flex items-center gap-1.5">
                        <Lock className="w-3.5 h-3.5 text-primary" />
                        Two-Step Verification Password
                      </label>
                      <Input
                        id="sec-auth-2fa"
                        type="password"
                        placeholder={twoFactorHint ? `2FA password (Hint: ${twoFactorHint})` : 'Enter your 2FA password'}
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        className="text-xs"
                        autoFocus
                        disabled={loading}
                      />
                      {twoFactorHint && (
                        <p className="text-[11px] text-muted-foreground">
                          Hint: {twoFactorHint}
                        </p>
                      )}
                    </div>

                    <div className="flex gap-2">
                      <Button
                        type="button"
                        variant="outline"
                        onClick={async () => {
                          setError(null);
                          setPassword('');
                          setTwoFactorHint(null);
                          if (twoFactorOrigin === 'qr') {
                            await api.cancelAddTurboAuth().catch(() => {});
                            setTab('qr');
                            setStep('phone');
                            setQrImage(null);
                            setQrExpired(false);
                            setQrScanned(false);
                            setQrError(null);
                          } else {
                            setStep('code');
                          }
                        }}
                        disabled={loading}
                        className="w-1/3 text-xs cursor-pointer"
                      >
                        Back
                      </Button>
                      <Button type="submit" disabled={loading || !password.trim()} className="w-2/3 text-xs cursor-pointer gap-1.5">
                        {loading && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                        <span>{loading ? 'Authorizing...' : 'Authorize'}</span>
                      </Button>
                    </div>
                  </form>
                )}
              </>
            )}

            {/* TAB 3: Session String Direct Paste */}
            {tab === 'session' && (
              <form onSubmit={handleImportSession} className="space-y-3.5">
                <div className="space-y-1.5">
                  <label htmlFor="sec-auth-session" className="text-xs font-medium text-foreground flex items-center gap-1.5">
                    <KeyRound className="w-3.5 h-3.5 text-primary" />
                    Telethon StringSession
                  </label>
                  <textarea
                    id="sec-auth-session"
                    rows={4}
                    placeholder="1BJWap1wBu8..."
                    value={sessionString}
                    onChange={(e) => setSessionString(e.target.value)}
                    className="w-full text-[11px] font-mono p-2.5 rounded-xl border border-border bg-accent/20 text-foreground resize-none focus:outline-none focus:ring-1 focus:ring-primary"
                    disabled={loading}
                  />
                  <p className="text-[11px] text-muted-foreground">
                    Paste an authorized Telethon StringSession string. Session data is transmitted securely over local loopback and is never stored in plaintext environment files.
                  </p>
                </div>

                <Button
                  type="submit"
                  disabled={loading || !sessionString.trim()}
                  className="w-full text-xs cursor-pointer"
                >
                  {loading ? 'Validating Session...' : 'Link Secondary Account'}
                </Button>
              </form>
            )}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
};
