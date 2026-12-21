import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useApp } from '@/context/AppContext';
import type { TabType } from '@/types';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Clapperboard,
  Download,
  Flame,
  Moon,
  Radio,
  Send,
  Settings,
  ShieldCheck,
  Sparkles,
  Sun,
} from 'lucide-react';

export const Header: React.FC = () => {
  const {
    activeTab,
    setActiveTab,
    authStatus,
    setAuthModalOpen,
    theme,
    toggleTheme,
    activeUploadsCount,
    failedUploadsCount,
  } = useApp();

  const [installPrompt, setInstallPrompt] = useState<any>(null);

  useEffect(() => {
    const handleBeforeInstall = (e: any) => {
      e.preventDefault();
      setInstallPrompt(e);
    };
    window.addEventListener('beforeinstallprompt', handleBeforeInstall);
    return () => window.removeEventListener('beforeinstallprompt', handleBeforeInstall);
  }, []);

  const handleInstallApp = async () => {
    if (!installPrompt) return;
    installPrompt.prompt();
    const result = await installPrompt.userChoice;
    if (result.outcome === 'accepted') {
      setInstallPrompt(null);
    }
  };

  const normalizedTab: TabType =
    activeTab === 'uploader' || activeTab === 'sniffer' || activeTab === 'history'
      ? 'dashboard'
      : activeTab;

  const tabs: { id: TabType; label: string; icon: React.ReactNode; shortcut: string; badge?: React.ReactNode }[] = useMemo(
    () => [
      {
        id: 'cinema',
        label: 'Cinema',
        icon: <Clapperboard className="w-4 h-4" />,
        shortcut: '1',
      },
      {
        id: 'dashboard',
        label: 'Dashboard',
        icon: <Radio className="w-4 h-4" />,
        shortcut: '2',
        badge:
          activeUploadsCount > 0 || failedUploadsCount > 0 ? (
            <span className="inline-flex items-center gap-1 shrink-0">
              {activeUploadsCount > 0 && (
                <span
                  title={`${activeUploadsCount} active or queued`}
                  aria-label={`${activeUploadsCount} active or queued uploads`}
                  className="min-w-5 h-5 px-1.5 rounded-full bg-zinc-900 text-zinc-50 border border-zinc-700/80 text-[10px] font-bold tabular-nums flex items-center justify-center shadow-xs"
                >
                  {activeUploadsCount}
                </span>
              )}
              {failedUploadsCount > 0 && (
                <span
                  title={`${failedUploadsCount} failed`}
                  aria-label={`${failedUploadsCount} failed uploads`}
                  className="min-w-5 h-5 px-1.5 rounded-full bg-rose-950 text-rose-100 border border-rose-500/50 text-[10px] font-bold tabular-nums flex items-center justify-center shadow-xs"
                >
                  {failedUploadsCount}
                </span>
              )}
            </span>
          ) : null,
      },
      {
        id: 'settings',
        label: 'Settings',
        icon: <Settings className="w-4 h-4" />,
        shortcut: '3',
      },
    ],
    [activeUploadsCount, failedUploadsCount]
  );

  const navRef = useRef<HTMLElement | null>(null);
  const tabRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const [indicator, setIndicator] = useState<{ left: number; width: number; ready: boolean }>({
    left: 0,
    width: 0,
    ready: false,
  });

  const updateIndicator = useCallback(() => {
    const activeEl = tabRefs.current[normalizedTab];
    if (activeEl && navRef.current) {
      setIndicator({
        left: activeEl.offsetLeft,
        width: activeEl.offsetWidth,
        ready: true,
      });
      activeEl.scrollIntoView({ behavior: 'smooth', inline: 'nearest', block: 'nearest' });
    }
  }, [normalizedTab]);

  useLayoutEffect(() => {
    updateIndicator();
    const timer = setTimeout(updateIndicator, 50);
    window.addEventListener('resize', updateIndicator);
    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== 'undefined' && navRef.current) {
      ro = new ResizeObserver(updateIndicator);
      ro.observe(navRef.current);
      Object.values(tabRefs.current).forEach((el) => {
        if (el) ro?.observe(el);
      });
    }
    return () => {
      clearTimeout(timer);
      window.removeEventListener('resize', updateIndicator);
      ro?.disconnect();
    };
  }, [updateIndicator, activeUploadsCount, failedUploadsCount]);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (
        !target ||
        target.tagName === 'INPUT' ||
        target.tagName === 'TEXTAREA' ||
        target.tagName === 'SELECT' ||
        target.isContentEditable ||
        Boolean(target.closest('[contenteditable="true"]')) ||
        Boolean(target.closest('[role="dialog"]')) ||
        Boolean(document.querySelector('[role="dialog"]')) ||
        e.metaKey ||
        e.ctrlKey
      ) {
        return;
      }

      if (!e.altKey) {
        const num = parseInt(e.key, 10);
        if (num >= 1 && num <= tabs.length) {
          e.preventDefault();
          setActiveTab(tabs[num - 1].id);
          return;
        }
      }

      if (e.altKey && e.key === 'ArrowLeft') {
        e.preventDefault();
        const currentIdx = tabs.findIndex((t) => t.id === normalizedTab);
        const prevIdx = (currentIdx - 1 + tabs.length) % tabs.length;
        setActiveTab(tabs[prevIdx].id);
      } else if (e.altKey && e.key === 'ArrowRight') {
        e.preventDefault();
        const currentIdx = tabs.findIndex((t) => t.id === normalizedTab);
        const nextIdx = (currentIdx + 1) % tabs.length;
        setActiveTab(tabs[nextIdx].id);
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [normalizedTab, setActiveTab, tabs]);

  return (
    <header className="sticky top-0 z-40 w-full border-b border-border/60 bg-card/90 backdrop-blur-xl transition-colors shrink-0">
      <div className="w-full px-3 sm:px-6 lg:px-8 h-13 sm:h-14 flex items-center justify-between gap-2 sm:gap-3">
        {/* Brand Section */}
        <button
          type="button"
          onClick={() => setActiveTab('cinema')}
          className="flex items-center gap-2 sm:gap-2.5 min-w-0 shrink cursor-pointer text-left rounded-lg focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none"
          title="Go to Cinema"
        >
          <div className="w-8 h-8 rounded-xl bg-gradient-to-tr from-sky-500 to-emerald-500 flex items-center justify-center shadow-md shadow-sky-500/20 text-white transition-transform hover:scale-105 shrink-0">
            <Send className="w-4 h-4 -rotate-12 translate-x-px" />
          </div>
          <div className="flex items-center gap-1.5 sm:gap-2 min-w-0">
            <span className="font-bold text-xs sm:text-sm tracking-tight text-foreground truncate">Velt</span>
            <Badge variant="outline" className="text-[10px] px-1.5 py-0 h-4 border-primary/35 text-primary bg-primary/10 shrink-0">
              PRO
            </Badge>
          </div>
        </button>

        {/* Slidable ReUI Navigation Quick Access */}
        <div className="hidden md:flex items-center max-w-full overflow-hidden">
          <nav
            ref={navRef}
            role="tablist"
            aria-label="Main Navigation"
            className="relative flex items-center gap-1 p-1 rounded-2xl bg-muted/50 border border-border/60 overflow-x-auto scrollbar-none scroll-smooth shadow-inner"
          >
            {/* Smooth Slidable Pill Indicator */}
            <div
              aria-hidden="true"
              className={`absolute left-0 top-1 bottom-1 rounded-xl bg-background border border-border/70 shadow-sm shadow-black/10 transition-[transform,width,opacity] duration-300 ease-[cubic-bezier(0.16,1,0.3,1)] will-change-transform pointer-events-none ${
                indicator.ready ? 'opacity-100' : 'opacity-0'
              }`}
              style={{
                transform: `translate3d(${indicator.left}px, 0, 0)`,
                width: `${indicator.width}px`,
              }}
            />

            {tabs.map((tab) => {
              const isActive = normalizedTab === tab.id;
              return (
                <button
                  key={tab.id}
                  ref={(el) => {
                    tabRefs.current[tab.id] = el;
                  }}
                  type="button"
                  role="tab"
                  aria-selected={isActive}
                  aria-current={isActive ? 'page' : undefined}
                  aria-label={`${tab.label} · ${tab.shortcut}`}
                  onClick={() => setActiveTab(tab.id)}
                  className={`relative z-10 flex items-center gap-2 px-3 py-1.5 rounded-xl text-xs font-medium transition-colors duration-200 cursor-pointer shrink-0 whitespace-nowrap select-none group focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none ${
                    isActive
                      ? 'text-foreground font-semibold'
                      : 'text-muted-foreground hover:text-foreground'
                  }`}
                  title={`${tab.label} · ${tab.shortcut}`}
                >
                  <span
                    aria-hidden="true"
                    className={`transition-transform duration-200 ${
                      isActive ? 'scale-110 text-primary' : 'group-hover:scale-105'
                    }`}
                  >
                    {tab.icon}
                  </span>
                  <span>{tab.label}</span>
                  {tab.badge}
                </button>
              );
            })}
          </nav>
        </div>

        {/* Right Action Items */}
        <div className="flex items-center gap-1.5 sm:gap-2 shrink-0 min-w-0">
          {/* PWA Install Button */}
          {installPrompt && (
            <Button
              variant="outline"
              size="sm"
              onClick={handleInstallApp}
              aria-label="Install Velt as local app"
              className="hidden sm:flex h-7 px-2 text-xs gap-1.5 border-primary/40 text-primary hover:bg-primary/10 cursor-pointer"
            >
              <Download className="w-3.5 h-3.5" />
              <span>Install App</span>
            </Button>
          )}

          <Button
            variant="ghost"
            size="icon"
            onClick={toggleTheme}
            aria-label={`Current theme: ${
              theme === 'cyber-emerald'
                ? 'Midnight Emerald'
                : theme === 'crimson-neon'
                ? 'Crimson Neon'
                : theme === 'dark'
                ? 'Onyx Dark'
                : 'Daylight'
            }. Click to switch theme`}
            className={`w-8 h-8 rounded-lg border transition-colors cursor-pointer ${
              theme === 'cyber-emerald'
                ? 'border-emerald-500/40 bg-emerald-500/10 hover:bg-emerald-500/20 shadow-sm shadow-emerald-500/10'
                : theme === 'crimson-neon'
                ? 'border-rose-500/40 bg-rose-500/10 hover:bg-rose-500/20 shadow-sm shadow-rose-500/10'
                : 'border-border/50 hover:bg-accent'
            }`}
            title={`Current: ${
              theme === 'cyber-emerald'
                ? 'Midnight Emerald (Cyber Core)'
                : theme === 'crimson-neon'
                ? 'Crimson Neon (Red Core)'
                : theme === 'dark'
                ? 'Onyx Dark'
                : 'Daylight'
            } — Click to switch`}
          >
            {theme === 'cyber-emerald' ? (
              <Sparkles className="w-3.5 h-3.5 text-emerald-400 animate-pulse" />
            ) : theme === 'crimson-neon' ? (
              <Flame className="w-3.5 h-3.5 text-rose-500 animate-pulse" />
            ) : theme === 'dark' ? (
              <Moon className="w-3.5 h-3.5 text-sky-400" />
            ) : (
              <Sun className="w-3.5 h-3.5 text-amber-500" />
            )}
          </Button>

          {/* Telegram MTProto Auth Status Button */}
          <button
            onClick={() => setAuthModalOpen(true)}
            aria-label={
              authStatus?.authenticated
                ? `Telegram account connected as ${authStatus.first_name || authStatus.username || 'user'}. Click to manage session`
                : 'Connect Telegram account via QR or phone'
            }
            className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border text-xs font-medium transition-colors duration-200 cursor-pointer focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none ${
              authStatus?.authenticated
                ? 'bg-emerald-500/10 border-emerald-500/35 text-emerald-700 dark:text-emerald-400 hover:bg-emerald-500/20 shadow-xs'
                : 'bg-primary text-primary-foreground hover:opacity-90 shadow-sm'
            }`}
          >
            <ShieldCheck className="w-3.5 h-3.5 shrink-0" />
            <span className="truncate max-w-[130px]">
              {authStatus?.authenticated
                ? authStatus.first_name || authStatus.username || 'Authorized'
                : 'Connect Telegram'}
            </span>
          </button>
        </div>
      </div>

      {/* Mobile Nav Bar */}
      <nav
        role="tablist"
        aria-label="Mobile Navigation"
        className="md:hidden flex items-center gap-1.5 border-t border-border/40 px-2 py-1.5 bg-card/90 overflow-x-auto scrollbar-none scroll-smooth"
      >
        {tabs.map((tab) => {
          const isActive = normalizedTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={isActive}
              aria-current={isActive ? 'page' : undefined}
              aria-label={`${tab.label} · ${tab.shortcut}`}
              title={`${tab.label} · ${tab.shortcut}`}
              onClick={() => setActiveTab(tab.id)}
              className={`relative flex-1 min-w-fit shrink-0 whitespace-nowrap flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium transition-colors duration-200 cursor-pointer select-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none ${
                isActive
                  ? 'bg-background text-foreground font-bold shadow-xs border border-border/70'
                  : 'text-muted-foreground hover:text-foreground'
              }`}
            >
              <span aria-hidden="true" className={isActive ? 'text-primary' : ''}>
                {tab.icon}
              </span>
              <span>{tab.label}</span>
              {tab.badge}
            </button>
          );
        })}
      </nav>
    </header>
  );
};
