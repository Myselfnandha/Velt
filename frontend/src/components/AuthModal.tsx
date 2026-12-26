import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useApp } from '@/context/AppContext';
import { api } from '@/services/api';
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
  AlertTriangle,
  CheckCircle2,
  Eye,
  EyeOff,
  HelpCircle,
  KeyRound,
  Loader2,
  Lock,
  LogOut,
  Phone,
  QrCode,
  RefreshCw,
  Settings2,
  ShieldCheck,
  Smartphone,
} from 'lucide-react';
import { ApiCredentialsGuideModal } from '@/components/ApiCredentialsGuideModal';
import {
  QrExpiryBar,
  QrScannedOverlay,
  TwoFactorStatusBanner,
} from '@/components/QrStatusIndicator';
import { useQrCountdown } from '@/hooks/useQrCountdown';

export const AuthModal: React.FC = () => {
  const { isAuthModalOpen, setAuthModalOpen, authStatus, refreshAuth, addToast } = useApp();

  const [loginMethod, setLoginMethod] = useState<'qr' | 'phone'>('qr');
  const [step, setStep] = useState<'phone' | 'code' | '2fa'>('phone');
  const [phone, setPhone] = useState('');
  const [code, setCode] = useState('');
  const [phoneCodeHash, setPhoneCodeHash] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showLogoutConfirm, setShowLogoutConfirm] = useState(false);

  const [qrImage, setQrImage] = useState<string | null>(null);
  const [qrLoading, setQrLoading] = useState(false);
  const [qrExpired, setQrExpired] = useState(false);
  const [qrError, setQrError] = useState<string | null>(null);
  const [qrExpiresAt, setQrExpiresAt] = useState<number | null>(null);
  const [qrExpiresIn, setQrExpiresIn] = useState<number | null>(null);
  const [qrScanned, setQrScanned] = useState<boolean>(false);
  const [isApproving, setIsApproving] = useState<boolean>(false);
  const [twoFactorOrigin, setTwoFactorOrigin] = useState<'qr' | 'code'>('code');
  const [twoFactorHint, setTwoFactorHint] = useState<string | null>(null);

  const [apiCheckState, setApiCheckState] = useState<'idle' | 'checking' | 'missing' | 'configured'>('idle');
  const [isEditingApi, setIsEditingApi] = useState(false);
  const [apiId, setApiId] = useState('');
  const [apiHash, setApiHash] = useState('');
  const [apiHashMasked, setApiHashMasked] = useState('');
  const [showApiHash, setShowApiHash] = useState(false);
  const [apiSaving, setApiSaving] = useState(false);
  const [apiError, setApiError] = useState<string | null>(null);
  const [justSavedApi, setJustSavedApi] = useState(false);
  const [isGuideOpen, setIsGuideOpen] = useState(false);

  const pollTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const approveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const qrStartInFlightRef = useRef(false);
  const modalOpenRef = useRef(isAuthModalOpen);
  useEffect(() => {
    // read via ref inside async poll timers so closing the modal stops stale state updates
    modalOpenRef.current = isAuthModalOpen;
  }, [isAuthModalOpen]);

  const isApiStepActive =
    !authStatus?.authenticated && (apiCheckState === 'missing' || isEditingApi);

  const isQrTimerActive =
    isAuthModalOpen &&
    !authStatus?.authenticated &&
    apiCheckState === 'configured' &&
    !isEditingApi &&
    loginMethod === 'qr' &&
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
  });

  const [prevAuthPhone, setPrevAuthPhone] = useState(authStatus?.phone);
  if (authStatus?.phone !== prevAuthPhone) {
    setPrevAuthPhone(authStatus?.phone);
    if (!phone && authStatus?.phone) {
      setPhone(authStatus.phone);
    }
  }

  const resetForm = useCallback(() => {
    setLoginMethod('qr');
    setStep('phone');
    setPhone('');
    setCode('');
    setPhoneCodeHash('');
    setPassword('');
    setError(null);
    setShowLogoutConfirm(false);
    setQrImage(null);
    setQrLoading(false);
    setQrExpired(false);
    setQrError(null);
    setQrExpiresAt(null);
    setQrExpiresIn(null);
    setQrScanned(false);
    setIsApproving(false);
    setTwoFactorOrigin('code');
    setTwoFactorHint(null);
    setIsEditingApi(false);
    setApiError(null);
    setApiHash('');
    setShowApiHash(false);
    setJustSavedApi(false);
    setIsGuideOpen(false);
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

  const handleStartQr = useCallback(async () => {
    if (qrStartInFlightRef.current) return;
    qrStartInFlightRef.current = true;
    clearQrTimer();
    setQrLoading(true);
    setQrExpired(false);
    setQrError(null);
    setQrScanned(false);

    try {
      const res = await api.startQrLogin();
      if (!modalOpenRef.current) return;
      if (res.qr_image) {
        setQrImage(res.qr_image);
      }
      setQrExpiresAt(typeof res.expires_at === 'number' ? res.expires_at : null);
      setQrExpiresIn(typeof res.expires_in === 'number' ? res.expires_in : 30);
      if (res.status === 'success' || res.status === 'authorized') {
        addToast({
          type: 'success',
          title: 'Authorized',
          message: 'Welcome back to Telegram!',
        });
        await refreshAuth();
        setAuthModalOpen(false);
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
  }, [addToast, clearQrTimer, refreshAuth, resetForm, setAuthModalOpen]);

  useEffect(() => {
    if (!isAuthModalOpen || authStatus?.authenticated) return;
    let cancelled = false;

    // check saved api credentials before starting qr/phone login so unconfigured installs land on step 1
    const checkApiCredentials = async () => {
      setApiCheckState('checking');
      setApiError(null);
      try {
        const settings = await api.getSettings();
        if (cancelled) return;
        const rawId = (settings.TG_API_ID ?? '').trim();
        const rawHash = (settings.TG_API_HASH ?? '').trim();
        const hasValidId = /^\d+$/.test(rawId) && Number(rawId) > 0;
        const hasValidHash = rawHash.length > 0;
        setApiId(hasValidId ? rawId : '');
        setApiHashMasked(hasValidHash ? rawHash : '');
        setApiCheckState(hasValidId && hasValidHash ? 'configured' : 'missing');
      } catch {
        // fail open on settings lookup error so auth issues don't trap users on a blank gate
        if (!cancelled) {
          setApiCheckState('configured');
        }
      }
    };

    void checkApiCredentials();
    return () => {
      cancelled = true;
    };
  }, [isAuthModalOpen, authStatus?.authenticated]);

  useEffect(() => {
    if (
      !isAuthModalOpen ||
      authStatus?.authenticated ||
      apiCheckState !== 'configured' ||
      isEditingApi ||
      loginMethod !== 'qr' ||
      step === '2fa' ||
      qrExpired ||
      qrError
    ) {
      clearQrTimer();
      return;
    }

    if (!qrImage && !qrLoading && !qrStartInFlightRef.current) {
      void handleStartQr();
    }

    pollTimerRef.current = setInterval(async () => {
      try {
        const res = await api.getQrStatus();
        if (typeof res.expires_at === 'number') setQrExpiresAt(res.expires_at);
        if (typeof res.expires_in === 'number') setQrExpiresIn(res.expires_in);
        if (res.status === 'scanned') {
          setQrScanned(true);
        } else if (res.status === 'success' || res.status === 'authorized') {
          clearQrTimer();
          setQrScanned(true);
          setIsApproving(true);
          approveTimerRef.current = setTimeout(async () => {
            if (!modalOpenRef.current) return;
            addToast({
              type: 'success',
              title: 'Authorized',
              message: `Welcome, ${res.user?.first_name || 'Telegram User'}!`,
            });
            await refreshAuth();
            setIsApproving(false);
            setAuthModalOpen(false);
            resetForm();
          }, 800);
        } else if (res.status === '2fa_required') {
          clearQrTimer();
          setQrScanned(true);
          addToast({
            type: 'info',
            title: 'QR Scanned • 2FA Required',
            message: 'QR verified! Please enter your Two-Step Verification Cloud Password.',
          });
          setTwoFactorOrigin('qr');
          setTwoFactorHint(res.hint || null);
          setPassword('');
          setError(null);
          setLoginMethod('phone');
          setStep('2fa');
        } else if (res.status === 'expired') {
          clearQrTimer();
          setQrScanned(false);
          setQrExpired(false);
          if (modalOpenRef.current && loginMethod === 'qr' && !authStatus?.authenticated && !qrStartInFlightRef.current) {
            void handleStartQr();
          }
        } else if (res.status === 'error') {
          clearQrTimer();
          setQrScanned(false);
          setQrError(res.message || 'QR session error. Please refresh.');
        }
      } catch {
      }
    }, 1500);

    return () => clearQrTimer();
  }, [
    isAuthModalOpen,
    authStatus?.authenticated,
    apiCheckState,
    isEditingApi,
    loginMethod,
    step,
    qrExpired,
    qrImage,
    qrLoading,
    qrError,
    addToast,
    clearQrTimer,
    handleStartQr,
    refreshAuth,
    resetForm,
    setAuthModalOpen,
  ]);

  const handleSaveApiCredentials = async (e: React.FormEvent) => {
    e.preventDefault();
    if (apiSaving) return;

    const cleanId = apiId.trim();
    const cleanHash = apiHash.trim();

    if (!cleanId || !/^\d+$/.test(cleanId) || Number(cleanId) <= 0) {
      setApiError('API ID must be a positive number (digits only).');
      return;
    }

    const keepingExistingHash = !cleanHash && isEditingApi && Boolean(apiHashMasked);
    if (!keepingExistingHash) {
      if (!/^[a-fA-F0-9]{32}$/.test(cleanHash)) {
        setApiError('API Hash must be a 32-character hexadecimal string.');
        return;
      }
    }

    setApiSaving(true);
    setApiError(null);

    try {
      const payload: Record<string, string> = { TG_API_ID: cleanId };
      if (!keepingExistingHash) {
        payload.TG_API_HASH = cleanHash;
      }
      await api.updateSettings(payload);

      if (!keepingExistingHash) {
        const masked = `${cleanHash.slice(0, 2)}••••••${cleanHash.slice(-2)}`;
        setApiHashMasked(masked);
      }
      setApiHash('');
      setShowApiHash(false);
      setApiCheckState('configured');
      setIsEditingApi(false);
      setJustSavedApi(true);
      setQrError(null);
      setQrExpired(false);
      setQrImage(null);
      setError(null);
      addToast({
        type: 'success',
        title: 'API Credentials Saved',
        message: 'Now connect your Telegram account to finish setup.',
      });
    } catch (err: any) {
      const msg = err?.message || 'Failed to save API credentials.';
      setApiError(msg);
      addToast({ type: 'error', title: 'Save Failed', message: msg });
    } finally {
      setApiSaving(false);
    }
  };

  const handleOpenEditApi = async () => {
    clearQrTimer();
    await api.cancelQrLogin().catch(() => {});
    setApiError(null);
    setApiHash('');
    setShowApiHash(false);
    setIsEditingApi(true);
  };

  const handleSendCode = async (e: React.FormEvent) => {
    e.preventDefault();
    if (loading || !phone.trim()) return;

    setLoading(true);
    setError(null);

    try {
      const res = await api.sendCode(phone.trim());
      setPhoneCodeHash(res.phone_code_hash);
      setStep('code');
      addToast({
        type: 'info',
        title: 'Code Sent',
        message: 'A Telegram confirmation code was sent to your active devices.',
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
      const res = await api.signIn(phone.trim(), code.trim(), phoneCodeHash);
      if (res.status === '2fa_required') {
        setTwoFactorOrigin('code');
        setTwoFactorHint(res.hint || null);
        setPassword('');
        setStep('2fa');
        addToast({
          type: 'info',
          title: '2FA Required',
          message: 'Please enter your Two-Step Verification Cloud Password.',
        });
      } else if (res.authenticated || res.status === 'authorized' || res.status === 'success') {
        addToast({
          type: 'success',
          title: 'Authorized',
          message: `Welcome, ${res.user?.first_name || res.first_name || 'Telegram User'}!`,
        });
        await refreshAuth();
        setAuthModalOpen(false);
        resetForm();
      } else {
        setError(res.message || 'Verification failed. Please check the code.');
      }
    } catch (err: any) {
      if (err.message && err.message.toLowerCase().includes('2fa')) {
        setTwoFactorOrigin('code');
        setStep('2fa');
      } else {
        setError(err.message || 'Verification failed. Please check the code.');
        addToast({ type: 'error', title: 'Verification Failed', message: err.message });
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
      const res = await api.verify2FA(password.trim());
      if (res?.authenticated || res?.status === 'authorized' || res?.status === 'success') {
        addToast({
          type: 'success',
          title: 'Authorized',
          message: `Welcome back, ${res.user?.first_name || res.first_name || 'User'}!`,
        });
        await refreshAuth();
        setAuthModalOpen(false);
        resetForm();
      } else {
        setError(res?.message || '2FA authentication failed');
      }
    } catch (err: any) {
      try {
        const checkStatus = await api.getAuthStatus();
        if (checkStatus.authenticated) {
          addToast({
            type: 'success',
            title: 'Authorized',
            message: `Welcome back, ${checkStatus.first_name || 'User'}!`,
          });
          await refreshAuth();
          setAuthModalOpen(false);
          resetForm();
          return;
        }
      } catch (fallbackErr) {
        console.debug('Fallback auth status check notice:', fallbackErr);
      }
      const msg = err.message || 'Incorrect 2FA password';
      const isExpired = err?.status === 410 || msg.toLowerCase().includes('expired');
      if (isExpired) {
        setPassword('');
        setTwoFactorHint(null);
        if (twoFactorOrigin === 'qr') {
          setLoginMethod('qr');
          setStep('phone');
          setQrImage(null);
          setQrExpired(false);
          setQrError(null);
        } else {
          setStep('phone');
        }
      }
      setError(msg);
      addToast({ type: 'error', title: isExpired ? 'Session Expired' : '2FA Failed', message: msg });
    } finally {
      setLoading(false);
    }
  };

  const handleLogout = async () => {
    if (loading) return;
    setLoading(true);
    try {
      await api.logout();
      await refreshAuth();
      addToast({ type: 'info', title: 'Logged Out', message: 'Signed out of Telegram session.' });
      setAuthModalOpen(false);
      resetForm();
    } catch (err: any) {
      addToast({ type: 'error', title: 'Error', message: err.message });
    } finally {
      setLoading(false);
    }
  };

  return (
    <>
    <Dialog
      open={isAuthModalOpen}
      onOpenChange={(open) => {
        setAuthModalOpen(open);
        if (!open) {
          clearQrTimer();
          if (!authStatus?.authenticated) {
            api.cancelQrLogin().catch(() => {});
          }
          resetForm();
        }
      }}
    >
      <DialogContent className="sm:max-w-md bg-card/95 backdrop-blur-xl border-border shadow-2xl">
        <DialogHeader>
          <div className="flex items-center gap-2 mb-1">
            <div className="p-2 rounded-lg bg-primary/10 text-primary">
              {isApiStepActive ? <KeyRound className="w-5 h-5" /> : <ShieldCheck className="w-5 h-5" />}
            </div>
            <DialogTitle className="text-lg font-semibold">
              {authStatus?.authenticated
                ? 'Telegram Account'
                : isApiStepActive
                  ? isEditingApi
                    ? 'Edit Telegram API Credentials'
                    : 'Set Up Telegram API Credentials'
                  : 'Connect Telegram MTProto'}
            </DialogTitle>
          </div>
          <DialogDescription className="text-xs text-muted-foreground">
            {authStatus?.authenticated
              ? 'Your active MTProto session has direct access to cloud storage, channels, and video streaming.'
              : isApiStepActive
                ? 'Enter your personal Telegram API ID and API Hash from my.telegram.org before signing in.'
                : 'Sign in to access your channels, upload up to 4GB files, and stream high-speed video.'}
          </DialogDescription>
        </DialogHeader>

        {authStatus?.authenticated ? (
          <div className="space-y-4 py-2">
            <div className="p-4 rounded-xl border border-border bg-accent/30 space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs text-muted-foreground">Status</span>
                <Badge variant="outline" className="bg-emerald-500/10 text-emerald-500 border-emerald-500/20 gap-1.5">
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
                  Authorized
                </Badge>
              </div>

              <div className="flex items-center gap-3 pt-2">
                <div className="w-10 h-10 rounded-full bg-primary/20 flex items-center justify-center font-bold text-primary">
                  {authStatus.first_name ? authStatus.first_name.charAt(0).toUpperCase() : 'U'}
                </div>
                <div>
                  <div className="text-sm font-semibold text-foreground">
                    {authStatus.first_name || 'Telegram User'}
                  </div>
                  {authStatus.username && (
                    <div className="text-xs text-muted-foreground">@{authStatus.username}</div>
                  )}
                </div>
              </div>

              {authStatus.phone && (
                <div className="text-xs text-muted-foreground pt-1 flex items-center gap-1.5">
                  <Phone className="w-3.5 h-3.5" />
                  <span>{authStatus.phone}</span>
                </div>
              )}
            </div>

            {!showLogoutConfirm ? (
              <Button
                variant="outline"
                className="w-full gap-2 cursor-pointer text-destructive border-destructive/30 hover:bg-destructive/10 hover:border-destructive/50"
                onClick={() => setShowLogoutConfirm(true)}
                disabled={loading}
              >
                <LogOut className="w-4 h-4" />
                <span>Log Out from Telegram</span>
              </Button>
            ) : (
              <div className="p-3.5 rounded-xl border border-destructive/40 bg-destructive/10 space-y-3 animate-in fade-in-50">
                <div className="flex items-start gap-2.5">
                  <AlertTriangle className="w-4 h-4 text-destructive shrink-0 mt-0.5" />
                  <div className="space-y-1">
                    <div className="text-xs font-semibold text-destructive">
                      Revoke Telegram Authorization?
                    </div>
                    <p className="text-[11px] text-muted-foreground leading-relaxed">
                      This will disconnect your local MTProto session. You will need to sign in again via QR code or phone OTP to stream media.
                    </p>
                    <p className="text-[10px] text-muted-foreground/80 leading-relaxed">
                      <strong>Note:</strong> Your saved videos, channels, and cached media on disk remain completely safe in your Telegram account — this only revokes local authentication. Any active playback or streaming will stop.
                    </p>
                  </div>
                </div>

                <div className="flex items-center gap-2 pt-1">
                  <Button
                    variant="destructive"
                    size="sm"
                    className="flex-1 gap-1.5 cursor-pointer"
                    onClick={handleLogout}
                    disabled={loading}
                  >
                    <LogOut className="w-3.5 h-3.5" />
                    <span>{loading ? 'Revoking Session...' : 'Confirm Disconnect'}</span>
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setShowLogoutConfirm(false)}
                    disabled={loading}
                    className="cursor-pointer text-xs"
                  >
                    Cancel
                  </Button>
                </div>
              </div>
            )}
          </div>
        ) : apiCheckState === 'checking' && !isEditingApi ? (
          <div className="py-10 flex flex-col items-center justify-center gap-2.5 text-muted-foreground">
            <Loader2 className="w-6 h-6 animate-spin text-primary" />
            <span className="text-xs">Checking Telegram API configuration...</span>
          </div>
        ) : isApiStepActive ? (
          <form onSubmit={handleSaveApiCredentials} className="py-2 space-y-4">
            <div className="flex items-center justify-between text-[11px] text-muted-foreground bg-accent/30 border border-border rounded-lg px-3 py-2">
              <span className="font-medium text-foreground">Step 1 of 2 · API Credentials</span>
              <span>Next: Connect Telegram</span>
            </div>

            {apiError && (
              <div className="p-3 rounded-lg bg-destructive/10 border border-destructive/20 text-xs text-destructive">
                {apiError}
              </div>
            )}

            <div className="space-y-1.5">
              <label htmlFor="onboarding-api-id" className="text-xs font-medium text-foreground">
                API ID
              </label>
              <Input
                id="onboarding-api-id"
                type="text"
                inputMode="numeric"
                placeholder="12345678"
                value={apiId}
                onChange={(e) => {
                  setApiId(e.target.value.replace(/\D/g, ''));
                  setApiError(null);
                }}
                className="h-10 font-mono"
                disabled={apiSaving}
                autoFocus
                required
              />
              <p className="text-[11px] text-muted-foreground">
                Numeric App api_id from my.telegram.org (digits only).
              </p>
            </div>

            <div className="space-y-1.5">
              <label htmlFor="onboarding-api-hash" className="text-xs font-medium text-foreground">
                API Hash
              </label>
              <div className="relative">
                <Input
                  id="onboarding-api-hash"
                  type={showApiHash ? 'text' : 'password'}
                  placeholder={
                    isEditingApi && apiHashMasked
                      ? `Saved (${apiHashMasked}) — leave blank to keep`
                      : '32-character hex string'
                  }
                  value={apiHash}
                  onChange={(e) => {
                    setApiHash(e.target.value.trim());
                    setApiError(null);
                  }}
                  className="h-10 pr-10 font-mono"
                  disabled={apiSaving}
                  required={!(isEditingApi && Boolean(apiHashMasked))}
                />
                <button
                  type="button"
                  onClick={() => setShowApiHash((prev) => !prev)}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground cursor-pointer p-1"
                  aria-label={showApiHash ? 'Hide API Hash' : 'Show API Hash'}
                  tabIndex={-1}
                >
                  {showApiHash ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                </button>
              </div>
              <p className="text-[11px] text-muted-foreground">
                {isEditingApi && apiHashMasked
                  ? 'Leave blank to keep your existing API Hash, or paste a new 32-character hex string.'
                  : '32-character App api_hash. Stored locally only and never shared.'}
              </p>
            </div>

            <div className="flex items-center justify-between pt-0.5">
              <button
                type="button"
                onClick={() => setIsGuideOpen(true)}
                className="inline-flex items-center gap-1.5 text-xs font-medium text-primary hover:underline cursor-pointer"
              >
                <HelpCircle className="w-3.5 h-3.5" />
                How to get API ID &amp; API Hash?
              </button>
            </div>

            <div className="flex gap-2 pt-1">
              {isEditingApi && (
                <Button
                  type="button"
                  variant="outline"
                  className="flex-1 h-10 cursor-pointer"
                  disabled={apiSaving}
                  onClick={() => {
                    setIsEditingApi(false);
                    setApiError(null);
                    setApiHash('');
                    setShowApiHash(false);
                  }}
                >
                  Cancel
                </Button>
              )}
              <Button
                type="submit"
                className={`${isEditingApi ? 'flex-1' : 'w-full'} h-10 cursor-pointer gap-1.5`}
                disabled={apiSaving}
              >
                {apiSaving && <Loader2 className="w-4 h-4 animate-spin" />}
                <span>
                  {apiSaving ? 'Saving...' : isEditingApi ? 'Save & Continue' : 'Save & Continue to Login'}
                </span>
              </Button>
            </div>
          </form>
        ) : (
          <div className="py-2 space-y-4">
            {justSavedApi && (
              <div className="p-2.5 rounded-lg bg-emerald-500/10 border border-emerald-500/20 text-[11px] text-emerald-500 flex items-start gap-2">
                <CheckCircle2 className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                <span className="leading-relaxed">
                  API credentials saved. If Telegram login fails to start right away, restart TPot.G once to load them.
                </span>
              </div>
            )}
            {step !== '2fa' && (
              <div className="grid grid-cols-2 gap-1.5 p-1 bg-accent/40 rounded-xl border border-border">
                <button
                  type="button"
                  onClick={() => {
                    if (loginMethod === 'qr') return;
                    setLoginMethod('qr');
                    setStep('phone');
                    setError(null);
                    setQrError(null);
                    setQrExpired(false);
                    setQrImage(null);
                  }}
                  className={`py-2 px-3 rounded-lg text-xs font-medium transition-all cursor-pointer flex items-center justify-center gap-2 ${
                    loginMethod === 'qr'
                      ? 'bg-card text-foreground shadow-xs font-semibold'
                      : 'text-muted-foreground hover:text-foreground'
                  }`}
                >
                  <QrCode className="w-4 h-4 text-primary" />
                  Quick QR Scan
                </button>
                <button
                  type="button"
                  onClick={async () => {
                    setLoginMethod('phone');
                    setStep('phone');
                    setError(null);
                    clearQrTimer();
                    await api.cancelQrLogin().catch(() => {});
                  }}
                  className={`py-2 px-3 rounded-lg text-xs font-medium transition-all cursor-pointer flex items-center justify-center gap-2 ${
                    loginMethod === 'phone'
                      ? 'bg-card text-foreground shadow-xs font-semibold'
                      : 'text-muted-foreground hover:text-foreground'
                  }`}
                >
                  <Phone className="w-4 h-4 text-primary" />
                  Phone Number
                </button>
              </div>
            )}

            {error && (
              <div className="p-3 rounded-lg bg-destructive/10 border border-destructive/20 text-xs text-destructive">
                {error}
              </div>
            )}

            {loginMethod === 'qr' && step !== '2fa' && (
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
                        alt="Telegram QR Login"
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

                    {(qrScanned || isApproving) && !qrExpired && (
                      <QrScannedOverlay
                        title={isApproving ? 'QR Code Approved!' : 'QR Code Scanned!'}
                        subtitle={
                          isApproving
                            ? 'Connecting session & enabling Multi-Account Turbo...'
                            : 'Waiting for Telegram confirmation...'
                        }
                      />
                    )}

                    {qrExpired && (
                      <div className="absolute inset-0 bg-background/80 backdrop-blur-xs rounded-2xl flex flex-col items-center justify-center p-4 text-center gap-2.5">
                        <Badge variant="outline" className="bg-destructive/10 text-destructive border-destructive/20">
                          QR Expired
                        </Badge>
                        <p className="text-xs text-muted-foreground">This login code has expired for security.</p>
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

                <div className="p-3 rounded-xl bg-accent/30 border border-border space-y-2">
                  <div className="text-xs font-semibold text-foreground flex items-center gap-1.5">
                    <Smartphone className="w-3.5 h-3.5 text-primary" />
                    How to log in with Telegram:
                  </div>
                  <ol className="text-[11px] text-muted-foreground space-y-1 list-decimal list-inside pl-1 leading-relaxed">
                    <li>Open <strong>Telegram</strong> on your phone</li>
                    <li>Go to <strong>Settings → Devices → Link Desktop Device</strong></li>
                    <li>Point your camera at the QR code above</li>
                  </ol>
                </div>
              </div>
            )}

            {loginMethod === 'phone' && step === 'phone' && (
              <form onSubmit={handleSendCode} className="space-y-4">
                <div className="space-y-1.5">
                  <label htmlFor="auth-phone-input" className="text-xs font-medium text-foreground">Phone Number</label>
                  <div className="relative">
                    <Phone className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
                    <Input
                      id="auth-phone-input"
                      type="tel"
                      placeholder="+1234567890"
                      value={phone}
                      onChange={(e) => setPhone(e.target.value)}
                      className="pl-9 h-10"
                      disabled={loading}
                      required
                      autoFocus
                    />
                  </div>
                  <p className="text-[11px] text-muted-foreground">
                    Include country code (e.g. +1 for US, +91 for India).
                  </p>
                </div>
                <Button type="submit" className="w-full h-10 cursor-pointer" disabled={loading}>
                  {loading ? 'Sending code...' : 'Send Verification Code'}
                </Button>
              </form>
            )}

            {loginMethod === 'phone' && step === 'code' && (
              <form onSubmit={handleSignIn} className="space-y-4">
                <div className="space-y-1.5">
                  <label htmlFor="auth-code-input" className="text-xs font-medium text-foreground">Verification Code</label>
                  <div className="relative">
                    <KeyRound className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
                    <Input
                      id="auth-code-input"
                      type="text"
                      placeholder="12345"
                      value={code}
                      onChange={(e) => setCode(e.target.value)}
                      className="pl-9 h-10 tracking-widest font-mono"
                      disabled={loading}
                      required
                      autoFocus
                    />
                  </div>
                  <p className="text-[11px] text-muted-foreground">
                    Enter the code sent to your active Telegram application.
                  </p>
                </div>
                <div className="flex gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    className="flex-1 cursor-pointer"
                    onClick={() => setStep('phone')}
                    disabled={loading}
                  >
                    Back
                  </Button>
                  <Button type="submit" className="flex-1 cursor-pointer" disabled={loading}>
                    {loading ? 'Signing in...' : 'Sign In'}
                  </Button>
                </div>
              </form>
            )}

            {step === '2fa' && (
              <form onSubmit={handle2FA} className="space-y-4">
                <TwoFactorStatusBanner fromQr={twoFactorOrigin === 'qr'} loading={loading} />
                <div className="space-y-1.5">
                  <label htmlFor="auth-2fa-input" className="text-xs font-medium text-foreground">2FA Cloud Password</label>
                  <div className="relative">
                    <Lock className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
                    <Input
                      id="auth-2fa-input"
                      type="password"
                      placeholder={twoFactorHint ? `Password (Hint: ${twoFactorHint})` : 'Enter your 2FA password'}
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      className="pl-9 h-10"
                      disabled={loading}
                      required
                      autoFocus
                    />
                  </div>
                  <p className="text-[11px] text-muted-foreground">
                    Your Telegram account is protected with Two-Step Verification.
                    {twoFactorHint ? ` Hint: ${twoFactorHint}` : ''}
                  </p>
                </div>
                <div className="flex gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    className="w-1/3 h-10 cursor-pointer"
                    disabled={loading}
                    onClick={async () => {
                      setError(null);
                      setPassword('');
                      setTwoFactorHint(null);
                      if (twoFactorOrigin === 'qr') {
                        await api.cancelQrLogin().catch(() => {});
                        setLoginMethod('qr');
                        setStep('phone');
                        setQrImage(null);
                        setQrExpired(false);
                        setQrScanned(false);
                        setQrError(null);
                      } else {
                        setStep('code');
                      }
                    }}
                  >
                    Back
                  </Button>
                  <Button type="submit" className="w-2/3 h-10 cursor-pointer gap-1.5" disabled={loading || !password.trim()}>
                    {loading && <Loader2 className="w-4 h-4 animate-spin" />}
                    <span>{loading ? 'Verifying 2FA...' : 'Unlock Account'}</span>
                  </Button>
                </div>
              </form>
            )}

            <div className="pt-2 border-t border-border/60 flex items-center justify-between">
              <span className="text-[11px] text-muted-foreground">
                {apiId ? `API ID: ${apiId}` : 'API credentials configured'}
              </span>
              <button
                type="button"
                onClick={() => void handleOpenEditApi()}
                className="inline-flex items-center gap-1 text-[11px] font-medium text-muted-foreground hover:text-primary transition-colors cursor-pointer"
              >
                <Settings2 className="w-3 h-3" />
                Edit API Credentials
              </button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
    <ApiCredentialsGuideModal open={isGuideOpen} onOpenChange={setIsGuideOpen} />
    </>
  );
};
