import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useApp, type DashboardSubTab } from '@/context/AppContext';
import { UploaderView } from './UploaderView';
import { SnifferView } from './SnifferView';
import { HistoryView } from './HistoryView';
import { Clock, Radio, Upload } from 'lucide-react';

interface ManagementDashboardViewProps {
  initialSubTab?: DashboardSubTab;
}

export const ManagementDashboardView: React.FC<ManagementDashboardViewProps> = ({
  initialSubTab,
}) => {
  const {
    dashboardSubTab,
    setDashboardSubTab,
    activeUploadsCount,
    failedUploadsCount,
  } = useApp();

  useEffect(() => {
    if (initialSubTab) {
      setDashboardSubTab(initialSubTab);
    }
  }, [initialSubTab, setDashboardSubTab]);

  const activeSubTab = dashboardSubTab;

  const tabs: { id: DashboardSubTab; label: string; icon: React.ReactNode; badge?: React.ReactNode }[] = useMemo(
    () => [
      {
        id: 'sniffer',
        label: 'Sniffer',
        icon: <Radio className="w-4 h-4" />,
      },
      {
        id: 'uploader',
        label: 'Upload',
        icon: <Upload className="w-4 h-4" />,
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
        id: 'history',
        label: 'History',
        icon: <Clock className="w-4 h-4" />,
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
    // keep the active underline aligned when tabs resize or badges appear
    const activeEl = tabRefs.current[activeSubTab];
    if (activeEl && navRef.current) {
      setIndicator({
        left: activeEl.offsetLeft,
        width: activeEl.offsetWidth,
        ready: true,
      });
      activeEl.scrollIntoView({ behavior: 'smooth', inline: 'nearest', block: 'nearest' });
    }
  }, [activeSubTab]);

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

  return (
    <div className="w-full h-full p-2 sm:p-2.5 flex flex-col gap-2 min-h-0 overflow-y-auto lg:overflow-hidden animate-in fade-in duration-300">
      <div className="shrink-0 flex justify-center">
        <nav
          ref={navRef}
          role="tablist"
          aria-label="Dashboard Navigation"
          className="relative flex items-center gap-1 p-1 rounded-2xl bg-muted/40 border border-border/60 backdrop-blur-md overflow-x-auto scrollbar-none scroll-smooth shadow-inner max-w-full"
        >
          <div
            aria-hidden="true"
            className={`absolute left-0 top-1 bottom-1 rounded-xl bg-background border border-border/70 shadow-sm shadow-black/10 transition-all duration-300 ease-[cubic-bezier(0.16,1,0.3,1)] pointer-events-none ${
              indicator.ready ? 'opacity-100' : 'opacity-0'
            }`}
            style={{
              transform: `translateX(${indicator.left}px)`,
              width: `${indicator.width}px`,
            }}
          />

          {tabs.map((tab) => {
            const isActive = activeSubTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                ref={(el) => {
                  tabRefs.current[tab.id] = el;
                }}
                role="tab"
                aria-selected={isActive}
                aria-current={isActive ? 'page' : undefined}
                onClick={() => setDashboardSubTab(tab.id)}
                className={`relative z-10 flex items-center gap-2 px-3 py-1.5 rounded-xl text-xs font-medium transition-colors duration-200 cursor-pointer shrink-0 whitespace-nowrap select-none group focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none ${
                  isActive
                    ? 'text-foreground font-semibold'
                    : 'text-muted-foreground hover:text-foreground'
                }`}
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

      {activeSubTab === 'sniffer' && (
        <div className="flex-1 min-h-0 overflow-y-auto rounded-xl border border-border/70 bg-card/65 backdrop-blur-md p-2 shadow-xs">
          <SnifferView />
        </div>
      )}

      {activeSubTab === 'uploader' && (
        <div className="flex-1 min-h-0 overflow-y-auto rounded-xl border border-border/70 bg-card/65 backdrop-blur-md p-2 shadow-xs">
          <UploaderView />
        </div>
      )}

      {activeSubTab === 'history' && (
        <div className="flex-1 min-h-0 overflow-y-auto rounded-xl border border-border/70 bg-card/65 backdrop-blur-md p-2 shadow-xs">
          <HistoryView />
        </div>
      )}
    </div>
  );
};
