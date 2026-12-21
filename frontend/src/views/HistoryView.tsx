import React, { useEffect, useMemo, useState } from 'react';
import type { UploadHistoryItem } from '@/types';
import { api } from '@/services/api';
import { cleanFileName, formatBytes } from '@/lib/formatters';
import { safeCopyToClipboard, readJsonStorage, writeJsonStorage } from '@/lib/clipboard';
import { useApp } from '@/context/AppContext';
import {
  createColumnHelper,
  useTable,
} from '@tanstack/react-table';
import {
  DataGrid,
  dataGridFeatures,
  type DataGridFeatures,
} from '@/components/reui/data-grid/data-grid';
import { DataGridTable } from '@/components/reui/data-grid/data-grid-table';
import { DataGridPagination } from '@/components/reui/data-grid/data-grid-pagination';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import { InlineSelect } from '@/components/ui/inline-select';
import { Skeleton } from '@/components/ui/skeleton';
import {
  AlertTriangle,
  ArrowDownUp,
  Clock,
  Copy,
  FileSpreadsheet,
  FileText,
  RefreshCw,
  Search,
  Trash2,
} from 'lucide-react';

const columnHelper = createColumnHelper<DataGridFeatures, UploadHistoryItem>();

const HISTORY_PREFS_KEY = 'tg_history_prefs';
const VALID_HISTORY_SORTS = ['date_desc', 'date_asc', 'size_desc', 'name'] as const;

interface HistoryPrefs {
  statusFilter: string;
  sortBy: 'date_desc' | 'date_asc' | 'size_desc' | 'name';
}

function readHistoryPrefs(): HistoryPrefs {
  const raw = readJsonStorage<Partial<HistoryPrefs>>(HISTORY_PREFS_KEY, {});
  return {
    statusFilter: typeof raw.statusFilter === 'string' && raw.statusFilter.length > 0 ? raw.statusFilter : 'all',
    sortBy: VALID_HISTORY_SORTS.includes(raw.sortBy as any) ? (raw.sortBy as HistoryPrefs['sortBy']) : 'date_desc',
  };
}

export const HistoryView: React.FC<{ isDocked?: boolean }> = ({ isDocked = false }) => {
  const { addToast, v3User } = useApp();
  const initialPrefs = useMemo(() => readHistoryPrefs(), []);
  const [history, setHistory] = useState<UploadHistoryItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [clearing, setClearing] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const [globalFilter, setGlobalFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState<string>(initialPrefs.statusFilter);
  const [sortBy, setSortBy] = useState<'date_desc' | 'date_asc' | 'size_desc' | 'name'>(initialPrefs.sortBy);

  useEffect(() => {
    writeJsonStorage(HISTORY_PREFS_KEY, { statusFilter, sortBy } satisfies HistoryPrefs);
  }, [statusFilter, sortBy]);

  const loadHistory = async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const data = await api.getHistory();
      setHistory(data || []);
    } catch (e: any) {
      setLoadError(e?.message || 'Failed to load transfer history.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    let active = true;
    const timer = setTimeout(() => {
      if (active) {
        void loadHistory();
      }
    }, 0);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, []);

  const handleClearHistory = async () => {
    if (clearing) return;
    setClearing(true);
    setConfirmClear(false);
    try {
      const res = await api.clearHistory();
      setHistory([]);
      addToast({
        type: 'info',
        title: 'History Cleared',
        message: `Removed ${res.deleted || 0} transfer logs.`,
      });
    } catch (err: any) {
      addToast({ type: 'error', title: 'Error', message: err.message });
    } finally {
      setClearing(false);
    }
  };

  const escapeCsvCell = (value: unknown): string => {
    const str = String(value ?? '');
    const neutralized = /^[=+\-@\t\r]/.test(str) ? `'${str}` : str;
    return `"${neutralized.replace(/"/g, '""')}"`;
  };

  const handleExportCsv = () => {
    if (history.length === 0) return;
    const headers = ['ID', 'Filename', 'File Size (Bytes)', 'Destination', 'Status', 'Date', 'Error'];
    const rows = history.map((item) => [
      escapeCsvCell(item.id),
      escapeCsvCell(item.filename),
      item.file_size,
      escapeCsvCell(item.chat_name || item.chat_id),
      escapeCsvCell(item.status),
      escapeCsvCell(item.created_at),
      escapeCsvCell(item.error_message || ''),
    ]);

    const csvContent = [headers.join(','), ...rows.map((r) => r.join(','))].join('\n');
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.setAttribute('download', `telegram_transfer_history_${Date.now()}.csv`);
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);

    addToast({
      type: 'success',
      title: 'CSV Exported',
      message: `Exported ${history.length} records to CSV.`,
    });
  };

  const filteredData = useMemo(() => {
    let result = [...history];

    if (statusFilter !== 'all') {
      result = result.filter((item) => item.status.toLowerCase() === statusFilter);
    }

    if (globalFilter.trim()) {
      const q = globalFilter.toLowerCase();
      result = result.filter(
        (item) =>
          item.filename.toLowerCase().includes(q) ||
          (item.chat_name && item.chat_name.toLowerCase().includes(q))
      );
    }

    result.sort((a, b) => {
      if (sortBy === 'date_desc') return b.created_at.localeCompare(a.created_at);
      if (sortBy === 'date_asc') return a.created_at.localeCompare(b.created_at);
      if (sortBy === 'size_desc') return b.file_size - a.file_size;
      if (sortBy === 'name') return a.filename.localeCompare(b.filename);
      return 0;
    });

    return result;
  }, [history, statusFilter, globalFilter, sortBy]);

  const columns = useMemo(
    () =>
      columnHelper.columns([
        columnHelper.accessor('filename', {
          header: 'File Name',
          cell: (info: any) => {
            const item = info.row.original as UploadHistoryItem;
            const displayName = cleanFileName(item.filename);
            return (
              <div className="flex items-center gap-2.5 max-w-sm min-w-[200px]">
                <div className="w-8 h-8 rounded-lg bg-primary/10 text-primary flex items-center justify-center shrink-0">
                  <FileText className="w-4 h-4" />
                </div>
                <div className="min-w-0">
                  <div className="text-xs font-semibold text-foreground truncate" title={item.filename}>
                    {displayName}
                  </div>
                  {item.error_message && (
                    <div className="text-[10px] text-destructive truncate flex items-center gap-1">
                      <AlertTriangle className="w-3 h-3 shrink-0" />
                      <span>{item.error_message}</span>
                    </div>
                  )}
                </div>
              </div>
            );
          },
        }),
        columnHelper.accessor('file_size', {
          header: 'Size',
          cell: (info: any) => (
            <span className="font-mono text-xs text-foreground/90">{formatBytes(info.getValue())}</span>
          ),
        }),
        columnHelper.accessor('chat_name', {
          header: 'Destination',
          cell: (info: any) => {
            const item = info.row.original as UploadHistoryItem;
            return (
              <div className="text-xs text-muted-foreground truncate max-w-[160px]" title={item.chat_name || item.chat_id}>
                {item.chat_name || item.chat_id}
              </div>
            );
          },
        }),
        columnHelper.accessor('status', {
          header: 'Status',
          cell: (info: any) => {
            const status = String(info.getValue() || '').toLowerCase();
            if (status === 'completed') {
              return (
                <Badge variant="outline" className="bg-emerald-500/10 text-emerald-400 border-emerald-500/20 text-[10px]">
                  Completed ✓
                </Badge>
              );
            }
            if (status === 'failed') {
              return (
                <Badge variant="destructive" className="text-[10px]">
                  Failed ✕
                </Badge>
              );
            }
            return (
              <Badge variant="secondary" className="text-[10px] uppercase">
                {status}
              </Badge>
            );
          },
        }),
        columnHelper.accessor('created_at', {
          header: 'Date & Time',
          cell: (info: any) => (
            <span className="font-mono text-[11px] text-muted-foreground whitespace-nowrap">
              {String(info.getValue() || '')}
            </span>
          ),
        }),
        columnHelper.display({
          id: 'actions',
          header: 'Actions',
          cell: (info: any) => {
            const item = info.row.original as UploadHistoryItem;
            return (
              <div className="flex items-center gap-1">
                {item.message_id && (
                  <Button
                    variant="ghost"
                    size="icon"
                    className="w-7 h-7 text-muted-foreground hover:text-foreground cursor-pointer"
                    onClick={async () => {
                      if (!item.message_id) return;
                      const url = await api.buildMediaAccessUrl(
                        'dl',
                        item.chat_id,
                        item.message_id,
                        item.filename,
                        Boolean(v3User),
                        'download',
                      );
                      const ok = await safeCopyToClipboard(url);
                      addToast({
                        type: ok ? 'success' : 'error',
                        title: ok ? 'Link Copied' : 'Copy Failed',
                        message: ok
                          ? 'Direct transfer link copied to clipboard.'
                          : 'Could not access clipboard.',
                      });
                    }}
                    title="Copy Direct Link"
                    aria-label={`Copy link for ${cleanFileName(item.filename)}`}
                  >
                    <Copy className="w-3.5 h-3.5" />
                  </Button>
                )}
              </div>
            );
          },
        }),
      ]),
    [addToast, v3User]
  );

  const table = useTable({
    features: dataGridFeatures,
    data: filteredData,
    columns,
  });

  if (isDocked) {
    return (
      <div className="w-full h-full flex flex-col gap-2 p-1 overflow-hidden">
        <div className="flex items-center gap-1.5 shrink-0">
          <div className="relative flex-1">
            <Search className="w-3.5 h-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground" />
            <Input
              placeholder="Search history..."
              value={globalFilter}
              onChange={(e) => setGlobalFilter(e.target.value)}
              className="pl-7.5 h-7 text-xs bg-muted/30"
            />
          </div>
          <Button
            variant="ghost"
            size="icon"
            onClick={loadHistory}
            disabled={loading}
            aria-label="Refresh history"
            className="h-7 w-7 shrink-0 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          </Button>
          {history.length > 0 && (
            confirmClear ? (
              <div className="flex items-center gap-1 shrink-0">
                <Button
                  variant="destructive"
                  size="sm"
                  onClick={handleClearHistory}
                  disabled={clearing}
                  className="h-7 px-2 text-[10px] cursor-pointer"
                >
                  Confirm
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setConfirmClear(false)}
                  disabled={clearing}
                  className="h-7 px-1.5 text-[10px] cursor-pointer"
                >
                  Cancel
                </Button>
              </div>
            ) : (
              <Button
                variant="ghost"
                size="icon"
                onClick={() => setConfirmClear(true)}
                aria-label="Clear all history"
                className="h-7 w-7 text-destructive shrink-0 cursor-pointer"
                title="Clear All History"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </Button>
            )
          )}
        </div>

        <div className="flex items-center gap-1 overflow-x-auto pb-0.5 scrollbar-none shrink-0">
          {(
            [
              { id: 'all', label: 'All' },
              { id: 'completed', label: 'Done' },
              { id: 'failed', label: 'Failed' },
            ] as const
          ).map((tab) => (
            <button
              type="button"
              key={tab.id}
              onClick={() => setStatusFilter(tab.id)}
              aria-pressed={statusFilter === tab.id}
              className={`text-[11px] px-2 py-0.5 rounded-full transition-colors cursor-pointer shrink-0 ${
                statusFilter === tab.id
                  ? 'bg-primary text-primary-foreground font-semibold shadow-2xs'
                  : 'bg-muted/40 text-muted-foreground hover:text-foreground'
              }`}
            >
              {tab.label}
            </button>
          ))}
          <Badge variant="secondary" className="ml-auto text-[9px] px-1.5 py-0 h-4 font-mono shrink-0">
            {filteredData.length}
          </Badge>
        </div>

        <div className="flex-1 min-h-0 overflow-y-auto space-y-1.5 pr-0.5 scrollbar-thin">
          {loadError ? (
            <div className="p-3 rounded-xl border border-destructive/25 bg-destructive/10 text-destructive text-xs flex flex-col gap-2">
              <div className="flex items-center gap-1.5">
                <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                <span>{loadError}</span>
              </div>
              <Button size="sm" variant="outline" onClick={loadHistory} className="h-7 text-xs self-start cursor-pointer">
                Retry
              </Button>
            </div>
          ) : loading && history.length === 0 ? (
            <div className="space-y-2 p-2">
              <Skeleton className="h-12 w-full rounded-xl" />
              <Skeleton className="h-12 w-full rounded-xl" />
              <Skeleton className="h-12 w-full rounded-xl" />
            </div>
          ) : filteredData.length === 0 ? (
            <div className="p-8 text-center text-xs text-muted-foreground">
              No transfer records.
            </div>
          ) : (
            filteredData.map((item) => {
              const displayName = cleanFileName(item.filename);
              const isDone = item.status?.toLowerCase() === 'completed';
              const isFailed = item.status?.toLowerCase() === 'failed';
              return (
                <div
                  key={item.id}
                  className="p-2 rounded-xl border border-border/60 bg-card/85 hover:bg-card hover:border-border transition-colors space-y-1 shadow-2xs"
                >
                  <div className="flex items-center gap-2">
                    <div className="w-6 h-6 rounded-md bg-primary/10 text-primary flex items-center justify-center shrink-0">
                      <FileText className="w-3.5 h-3.5" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="text-xs font-semibold text-foreground truncate" title={item.filename}>
                        {displayName}
                      </div>
                    </div>
                    <Badge
                      variant={isDone ? 'outline' : isFailed ? 'destructive' : 'secondary'}
                      className={`text-[9px] px-1.5 py-0 shrink-0 ${
                        isDone ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 border-emerald-500/30' : ''
                      }`}
                    >
                      {item.status}
                    </Badge>
                  </div>
                  <div className="flex items-center justify-between text-[10px] text-muted-foreground pt-0.5 border-t border-border/30">
                    <span className="truncate max-w-[130px]">{item.chat_name || item.chat_id}</span>
                    <span className="font-mono">{formatBytes(item.file_size)}</span>
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="w-full px-4 sm:px-6 lg:px-8 xl:px-10 py-6 space-y-6 animate-in fade-in duration-300">
      {/* Top Bar */}
      <div className="p-5 rounded-2xl border border-border/60 bg-card/85 shadow-sm space-y-4">
        <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-primary/10 text-primary flex items-center justify-center shrink-0 shadow-inner">
              <Clock className="w-5 h-5" />
            </div>
            <div>
              <div className="text-sm font-semibold text-foreground flex items-center gap-2">
                <span>Transfer & Upload History</span>
                <Badge variant="secondary" className="text-[10px]">
                  {history.length} Records
                </Badge>
              </div>
              <div className="text-xs text-muted-foreground mt-0.5">
                Powered by @reui/data-grid • High-performance SQLite WAL logs
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            <Button
              variant="outline"
              size="sm"
              onClick={handleExportCsv}
              disabled={history.length === 0}
              className="h-9 text-xs gap-1.5 cursor-pointer"
            >
              <FileSpreadsheet className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
              <span>Export CSV</span>
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={loadHistory}
              disabled={loading}
              className="h-9 text-xs cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 mr-1 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </Button>
            {history.length > 0 && (
              confirmClear ? (
                <div className="flex items-center gap-1.5">
                  <Button
                    variant="destructive"
                    size="sm"
                    onClick={handleClearHistory}
                    disabled={clearing}
                    className="h-9 text-xs cursor-pointer"
                  >
                    {clearing ? 'Clearing...' : 'Confirm Clear'}
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => setConfirmClear(false)}
                    disabled={clearing}
                    className="h-9 text-xs cursor-pointer"
                  >
                    Cancel
                  </Button>
                </div>
              ) : (
                <Button
                  variant="destructive"
                  size="sm"
                  onClick={() => setConfirmClear(true)}
                  className="h-9 text-xs gap-1.5 cursor-pointer"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  <span>Clear History</span>
                </Button>
              )
            )}
          </div>
        </div>

        {/* Filter, Sort, and Search Bar */}
        <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3 pt-2 border-t border-border/40">
          <div className="flex items-center gap-1.5 overflow-x-auto pb-1 scrollbar-none">
            {(
              [
                { id: 'all', label: 'All Transfers' },
                { id: 'completed', label: 'Completed' },
                { id: 'failed', label: 'Failed' },
              ] as const
            ).map((tab) => (
              <button
                type="button"
                key={tab.id}
                onClick={() => setStatusFilter(tab.id)}
                aria-pressed={statusFilter === tab.id}
                className={`text-xs px-3 py-1.5 rounded-lg transition-colors cursor-pointer shrink-0 ${
                  statusFilter === tab.id
                    ? 'bg-primary text-primary-foreground font-semibold shadow-sm'
                    : 'bg-muted/40 text-muted-foreground hover:text-foreground hover:bg-muted'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-2 flex-wrap sm:flex-nowrap">
            {/* Sort Dropdown */}
            <div className="flex items-center gap-1.5 px-2.5 h-8 rounded-lg border border-border bg-background text-xs">
              <ArrowDownUp className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
              <InlineSelect
                ariaLabel="Sort transfer history"
                value={sortBy}
                onValueChange={(val) => setSortBy(val)}
                options={[
                  { value: 'date_desc', label: 'Newest First' },
                  { value: 'date_asc', label: 'Oldest First' },
                  { value: 'size_desc', label: 'Largest Size' },
                  { value: 'name', label: 'Filename (A-Z)' },
                ]}
              />
            </div>

            <div className="relative w-full sm:w-60">
              <Search className="w-3.5 h-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
              <Input
                placeholder="Search history..."
                value={globalFilter}
                onChange={(e) => setGlobalFilter(e.target.value)}
                className="pl-8 h-8 text-xs"
              />
            </div>
          </div>
        </div>
      </div>

      {/* ReUI DataGrid Container */}
      <div className="rounded-2xl border border-border/70 bg-card/95 overflow-hidden shadow-sm">
        {loadError ? (
          <div className="p-8 text-center space-y-3">
            <div className="inline-flex items-center gap-2 px-3 py-2 rounded-xl bg-destructive/10 border border-destructive/20 text-destructive text-xs">
              <AlertTriangle className="w-4 h-4 shrink-0" />
              <span>{loadError}</span>
            </div>
            <div>
              <Button size="sm" variant="outline" onClick={loadHistory} className="text-xs cursor-pointer">
                Retry
              </Button>
            </div>
          </div>
        ) : loading && history.length === 0 ? (
          <div className="p-8 space-y-3">
            {Array.from({ length: 5 }).map((_, i) => (
              <Skeleton key={i} className="h-10 w-full rounded-lg" />
            ))}
          </div>
        ) : filteredData.length === 0 ? (
          <div className="p-16 text-center text-xs text-muted-foreground">
            No transfer records found.
          </div>
        ) : (
          <DataGrid table={table as any} recordCount={filteredData.length}>
            <div className="overflow-x-auto">
              <DataGridTable />
            </div>
            <div className="p-3 border-t border-border/40">
              <DataGridPagination />
            </div>
          </DataGrid>
        )}
      </div>
    </div>
  );
};
