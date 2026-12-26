import React, { Suspense, useState, useEffect } from 'react';
import { AppProvider, useApp } from '@/context/AppContext';
import { Header } from '@/components/Header';
import { NetworkWatchdogBanner } from '@/components/NetworkWatchdogBanner';
import { FloodWaitBanner } from '@/components/FloodWaitBanner';
import { AuthModal } from '@/components/AuthModal';
import { DeviceAuthGateModal } from '@/components/DeviceAuthGateModal';
import { ToastContainer } from '@/components/ToastContainer';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { ErrorStateBanner } from '@/components/ErrorStateBanner';
import { Button } from '@/components/ui/button';
import { Loader2, ShieldCheck, Lock, QrCode, WifiOff, RefreshCw } from 'lucide-react';
import { api } from '@/services/api';

const ManagementDashboardView = React.lazy(() =>
  import('@/views/ManagementDashboardView').then((m) => ({ default: m.ManagementDashboardView }))
);
const CinemaView = React.lazy(() => import('@/views/CinemaView').then((m) => ({ default: m.CinemaView })));
const SettingsView = React.lazy(() => import('@/views/SettingsView').then((m) => ({ default: m.SettingsView })));
const ReleasesView = React.lazy(() => import('@/views/ReleasesView').then((m) => ({ default: m.ReleasesView })));

const ViewLoadingFallback: React.FC = () => (
  <div
    role="status"
    aria-live="polite"
    className="w-full min-h-[50vh] flex flex-col items-center justify-center gap-3.5 p-8 relative"
  >
    <div className="fixed top-0 left-0 right-0 h-0.5 bg-primary/15 overflow-hidden z-50 pointer-events-none">
      <div className="h-full bg-gradient-to-r from-primary via-sky-400 to-primary rounded-full tg-progress-indeterminate" />
    </div>
    <div className="relative flex items-center justify-center">
      <div className="w-10 h-10 rounded-2xl bg-primary/10 border border-primary/20 animate-pulse flex items-center justify-center">
        <Loader2 className="w-5 h-5 text-primary animate-spin" />
      </div>
    </div>
    <div className="w-48 h-1.5 rounded-full bg-muted overflow-hidden border border-border/40" role="progressbar" aria-label="Loading...">
      <div className="h-full bg-gradient-to-r from-primary via-sky-400 to-primary rounded-full tg-progress-indeterminate" />
    </div>
    <p className="text-xs font-mono text-muted-foreground animate-pulse">Loading...</p>
  </div>
);

const MainLayout: React.FC = () => {
  const {
    activeTab,
    theme,
    isLocalNoAuth,
    authStatus,
    setAuthModalOpen,
    refreshV3User,
    isAuthLoading,
    authError,
    isBackendConnected,
    setIsBackendConnected,
  } = useApp();
  const [isDeviceGateOpen, setIsDeviceGateOpen] = useState(false);
  const [bootProgress, setBootProgress] = useState(18);
  const firstLaunchPromptedRef = React.useRef(false);
  const reloginPromptedRef = React.useRef(false);
  const hasWorkspaceAccess = isLocalNoAuth;

  useEffect(() => {
    // prompt login once on fresh local launch or expired session without spamming on re-renders
    if (hasWorkspaceAccess && authStatus && !authStatus.authenticated && !firstLaunchPromptedRef.current) {
      firstLaunchPromptedRef.current = true;
      setAuthModalOpen(true);
    }
    if (!isLocalNoAuth && authStatus && !authStatus.authenticated && authStatus.relogin_required && !reloginPromptedRef.current) {
      reloginPromptedRef.current = true;
      setAuthModalOpen(true);
    }
  }, [hasWorkspaceAccess, isLocalNoAuth, authStatus, setAuthModalOpen]);

  useEffect(() => {
    // creep up to 92% so the bar feels alive while waiting for backend boot
    if (!isAuthLoading) return;
    const timer = window.setInterval(() => {
      setBootProgress((prev) => {
        if (prev >= 92) return prev;
        const step = prev < 50 ? 9 : prev < 75 ? 5 : 2;
        return Math.min(92, prev + step);
      });
    }, 180);
    return () => window.clearInterval(timer);
  }, [isAuthLoading]);

  useEffect(() => {
    if (isLocalNoAuth) {
      return;
    }

    let cancelled = false;
    const checkDeviceAuth = async () => {
      try {
        const status = await api.getDeviceAuthStatus();
        if (!cancelled && status.auth_required && !status.authenticated) {
          setIsDeviceGateOpen(true);
        }
      } catch {
      }
    };
    checkDeviceAuth();

    const unsubAuth = api.onAuthRequired(() => {
      if (!isLocalNoAuth) {
        setIsDeviceGateOpen(true);
      }
    });

    return () => {
      cancelled = true;
      unsubAuth();
    };
  }, [isLocalNoAuth]);

  if (isAuthLoading) {
    const bootStage =
      bootProgress < 40
        ? 'Connecting to backend...'
        : bootProgress < 75
          ? 'Restoring Telegram session & Multi-Turbo pool...'
          : 'Preparing workspace...';
    return (
      <div className="h-screen w-screen bg-background text-foreground flex flex-col items-center justify-center gap-4 p-6 relative overflow-hidden">
        <div className="fixed top-0 left-0 right-0 h-1 bg-primary/15 overflow-hidden z-50">
          <div
            className="h-full bg-gradient-to-r from-primary via-sky-400 to-emerald-400 transition-[width] duration-200 ease-out"
            style={{ width: `${bootProgress}%` }}
          />
        </div>
        <div className="w-12 h-12 rounded-2xl bg-primary/10 border border-primary/20 flex items-center justify-center shadow-sm">
          <Loader2 className="w-6 h-6 text-primary animate-spin" />
        </div>
        <div className="w-full max-w-xs space-y-2 text-center">
          <p className="text-sm font-semibold tracking-tight text-foreground">
            Initializing TPot.G...
          </p>
          <div
            role="progressbar"
            aria-label="TPot.G initialization progress"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={bootProgress}
            className="relative w-full h-2 rounded-full bg-muted overflow-hidden border border-border/50"
          >
            <div
              className="h-full rounded-full bg-gradient-to-r from-primary via-sky-400 to-emerald-400 transition-[width] duration-200 ease-out"
              style={{ width: `${bootProgress}%` }}
            />
          </div>
          <div className="flex items-center justify-between text-[11px] font-mono text-muted-foreground">
            <span className="truncate">{bootStage}</span>
            <span className="shrink-0 tabular-nums">{bootProgress}%</span>
          </div>
        </div>
      </div>
    );
  }

  const isDashboardActive =
    activeTab === 'dashboard' || activeTab === 'uploader' || activeTab === 'sniffer' || activeTab === 'history';
  const boundaryKey = isDashboardActive ? 'dashboard' : activeTab;

  return (
    <div className="h-screen max-h-screen bg-background text-foreground flex flex-col antialiased selection:bg-primary/20 selection:text-primary overflow-hidden">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:px-4 focus:py-2 focus:bg-primary focus:text-primary-foreground focus:rounded-xl focus:shadow-xl focus:outline-none focus:ring-2 focus:ring-ring font-medium text-xs transition-opacity"
      >
        Skip to main content
      </a>

      <div
        aria-hidden="true"
        className={`fixed inset-0 pointer-events-none transition-opacity duration-700 ${theme === 'cyber-emerald'
            ? 'cyber-grid opacity-100'
            : theme === 'crimson-neon'
              ? 'crimson-grid opacity-100'
              : 'bg-[radial-gradient(ellipse_80%_80%_at_50%_-20%,rgba(56,189,248,0.06),rgba(255,255,255,0))] dark:bg-[radial-gradient(ellipse_80%_80%_at_50%_-20%,rgba(56,189,248,0.08),rgba(0,0,0,0))]'
          }`}
      />

      <Header />
      <NetworkWatchdogBanner />
      <FloodWaitBanner />

      <div className="flex-1 min-h-0 flex w-full relative overflow-hidden">
        <main
          id="main-content"
          tabIndex={-1}
          aria-label="Main Workspace Content"
          className="flex-1 min-h-0 min-w-0 w-full relative focus:outline-none flex flex-col overflow-hidden"
        >
          {!hasWorkspaceAccess ? (
            authError ? (
              <div className="flex-1 min-h-0 flex items-center justify-center p-6 animate-in fade-in">
                <div className="w-full max-w-md space-y-3">
                  <ErrorStateBanner
                    error={authError}
                    onRetry={() => void refreshV3User()}
                    retryLabel="Retry Connection"
                  />
                </div>
              </div>
            ) : (
              <div className="flex-1 min-h-0 flex flex-col items-center justify-center gap-4 text-center p-6 animate-in fade-in">
                <div className="w-14 h-14 rounded-2xl bg-primary/10 border border-primary/20 flex items-center justify-center text-primary shadow-lg shadow-primary/5">
                  <ShieldCheck className="w-7 h-7" />
                </div>
                <div className="space-y-1.5 max-w-sm">
                  <h2 className="text-xl font-bold tracking-tight">LAN Device Pairing Required</h2>
                  <p className="text-xs text-muted-foreground leading-relaxed">
                    Generate a 6-digit pairing code in Settings on your host TPot.G device to connect from this browser.
                  </p>
                </div>
                <button
                  onClick={() => setIsDeviceGateOpen(true)}
                  className="mt-2 inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-primary text-primary-foreground text-xs font-semibold shadow-md hover:opacity-95 transition-opacity cursor-pointer"
                >
                  <ShieldCheck className="w-4 h-4" />
                  <span>Enter Pairing Code</span>
                </button>
              </div>
            )
          ) : (
            <ErrorBoundary key={boundaryKey} context={`Workspace View (${boundaryKey})`}>
              <Suspense fallback={<ViewLoadingFallback />}>
                {isDashboardActive && (
                  <div className="flex-1 min-h-0 h-full flex flex-col overflow-hidden">
                    <ManagementDashboardView />
                  </div>
                )}
                {activeTab === 'cinema' && authStatus?.authenticated && (
                  <CinemaView />
                )}
                {activeTab === 'cinema' && !authStatus?.authenticated && !isAuthLoading && (
                  <div className="flex-1 min-h-0 h-full flex flex-col items-center justify-center p-8">
                    <div className="flex flex-col items-center justify-center gap-3 text-center">
                      <Lock className="w-10 h-10 text-muted-foreground" />
                      <h3 className="text-sm font-medium text-foreground">Telegram login required</h3>
                      <p className="text-xs text-muted-foreground max-w-xs">
                        Sign in to Telegram to view your media library. Cached content is hidden until you authenticate.
                      </p>
                      <Button
                        variant="default"
                        size="sm"
                        onClick={() => setAuthModalOpen(true)}
                        className="cursor-pointer gap-1.5"
                      >
                        <QrCode className="w-4 h-4" />
                        Connect Telegram
                      </Button>
                    </div>
                  </div>
                )}
                {activeTab === 'settings' && (
                  <div className="flex-1 min-h-0 overflow-y-auto cinema-scroll-smooth scrollbar-thin">
                    <SettingsView />
                  </div>
                )}
                {activeTab === 'releases' && <ReleasesView />}
              </Suspense>
            </ErrorBoundary>
          )}
        </main>
      </div>

      {!isBackendConnected && !isAuthLoading && (
        <div className="fixed inset-0 z-[100] bg-background flex flex-col items-center justify-center p-6 text-center backdrop-blur-sm">
          <div className="w-full max-w-md space-y-4 animate-in fade-in">
            <div className="w-14 h-14 rounded-2xl bg-rose-500/10 border border-rose-500/30 flex items-center justify-center text-rose-500 shadow-lg shadow-rose-500/5">
              <WifiOff className="w-7 h-7" />
            </div>
            <h2 className="text-xl font-bold tracking-tight">Backend Disconnected</h2>
            <p className="text-xs text-muted-foreground leading-relaxed">
              TPot.G backend is unreachable. Cached data is hidden until the connection is restored.
            </p>
            <button
              type="button"
              onClick={() => void api.getAuthStatus().then(() => setIsBackendConnected(true)).catch(() => setIsBackendConnected(false))}
              className="mt-2 inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-primary text-primary-foreground text-xs font-semibold shadow-md hover:opacity-95 transition-opacity cursor-pointer"
            >
              <RefreshCw className="w-4 h-4" />
              <span>Reconnect</span>
            </button>
          </div>
        </div>
      )}

      <AuthModal />
      <DeviceAuthGateModal
        isOpen={isDeviceGateOpen && !isLocalNoAuth}
        onSuccess={() => setIsDeviceGateOpen(false)}
      />
      <ToastContainer />
    </div>
  );
};

export default function App() {
  return (
    <AppProvider>
      <MainLayout />
    </AppProvider>
  );
}
